"""One private AI profile per installation. The UI never reads saved keys."""

from contextlib import contextmanager
from contextvars import ContextVar
from ipaddress import ip_address, ip_network
import os
from typing import Literal
from urllib.parse import urlsplit
import httpx
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from store import get, put, LOCK

PROVIDERS = {
    "orca": (
        "ORCAROUTER_API_KEY",
        "https://api.orcarouter.ai/v1",
        "deepseek/deepseek-v4.1-flash-1214-free",
    ),
    "vultr": (
        "VULTR_INFERENCE_API_KEY",
        "https://api.vultrinference.com/v1",
        "deepseek-v4.1-flash-1214:free",
    ),
}
LOCAL_BASE = "http://127.0.0.1:11434/v1"
CONFIG_ID = "0" * 32
CURRENT = ContextVar("current_backend", default=None)
NETWORKS = [
    ip_network(s)
    for s in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7")
]


def local_url(text):
    error = "Нужен адрес Ollama, LM Studio или локальный IP сервера с путём /v1."
    try:
        p = urlsplit(text.strip())
        host = p.hostname or ""
        port = p.port
        if host not in ("localhost", "host.docker.internal"):
            ip = ip_address(host)
            if not any(ip in block for block in NETWORKS):
                raise ValueError()
        if (
            p.scheme not in ("http", "https")
            or p.username is not None
            or p.password is not None
            or p.query
            or p.fragment
            or p.path.rstrip("/") not in ("", "/v1")
        ):
            raise ValueError()
        if port is not None and port < 1024 and port not in (80, 443):
            raise ValueError()
        if ":" in host:
            host = f"[{host}]"
        return f"{p.scheme}://{host}" + (f":{port}" if port else "") + "/v1"
    except (TypeError, ValueError) as exc:
        raise ValueError(error) from exc


def load():
    with LOCK:
        try:
            return get("settings", CONFIG_ID)
        except HTTPException as e:
            if e.status_code != 404:
                raise
            return {"id": CONFIG_ID, "default": "local", "profiles": {}}


def key_for(cfg, engine):
    profile = cfg["profiles"].get(engine, {})
    if "key" in profile:
        return profile["key"]
    return os.getenv(PROVIDERS[engine][0], "").strip() if engine in PROVIDERS else ""


def safe(cfg):
    local = cfg["profiles"].get("campus", {})
    enabled = [p for p in PROVIDERS if key_for(cfg, p)]
    if local.get("model"):
        enabled.append("campus")
    return {
        "engines": enabled,
        "default": cfg["default"] if cfg["default"] in enabled else "local",
        "base": local.get("base", LOCAL_BASE),
        "model": local.get("model", ""),
        "keys": {k: bool(key_for(cfg, k)) for k in (*PROVIDERS, "campus")},
    }


def endpoint(engine):
    selected = CURRENT.get()
    if selected and selected[0] == engine:
        return selected[1]
    cfg = load()
    if engine == "campus":
        item = cfg["profiles"].get("campus", {})
        if not item.get("model"):
            raise ValueError("Подключите модель в разделе «Настройки ИИ».")
        return local_url(item["base"]), item["model"], item.get("key", "")
    if engine not in PROVIDERS:
        raise ValueError("Неизвестный режим.")
    _, base, model = PROVIDERS[engine]
    key = key_for(cfg, engine)
    if not key:
        raise ValueError("Добавьте свой ключ в разделе «Настройки ИИ».")
    return base, model, key


@contextmanager
def bind(engine):
    # A running request keeps its original server, even if the teacher changes settings.
    token = CURRENT.set((engine, endpoint(engine)) if engine != "local" else None)
    try:
        yield
    finally:
        CURRENT.reset(token)


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    engine: Literal["local", "campus", "orca", "vultr"]
    base: str = Field(default=LOCAL_BASE, max_length=220)
    model: str = Field(default="", max_length=140)
    key: SecretStr = Field(default=SecretStr(""), max_length=400)
    clear_key: bool = Field(default=False, strict=True)


def prepared(body, cfg):
    engine = body.engine
    if engine == "local":
        return "", "", ""
    key = body.key.get_secret_value().strip()
    if key and (not key.isascii() or not key.isprintable() or " " in key):
        raise ValueError("Проверьте символы в ключе.")
    if body.clear_key:
        key = ""
    if engine == "campus":
        url = local_url(body.base)
        prev = cfg["profiles"].get("campus", {})
        if not key and not body.clear_key and prev.get("base") == url:
            key = prev.get("key", "")
        return url, body.model, key
    _, url, model = PROVIDERS[engine]
    if not key and not body.clear_key:
        key = key_for(cfg, engine)
    if not key:
        raise ValueError("Укажите ключ выбранного поставщика.")
    return url, model, key


def exchange(engine, connection, list_only=False):
    base, model, key = connection
    if not list_only and not model:
        raise ValueError("Укажите идентификатор загруженной модели.")
    if engine == "campus" and not list_only and model.lower().endswith(("-cloud", ":cloud")):
        raise ValueError("Выберите скачанную локальную модель.")
    options = dict(
        headers={"Authorization": "Bearer " + key} if key else {},
        follow_redirects=False,
        timeout=httpx.Timeout(120, connect=6),
        trust_env=engine != "campus",
    )
    try:
        if list_only:
            resp = httpx.get(base + "/models", **options)
        else:
            body = {
                "model": model,
                "messages": [{"role": "user", "content": 'Ответь только JSON {"ok":true}'}],
                "max_tokens": 500,
            }
            if engine == "orca":
                body.update(thinking={"type": "disabled"}, response_format={"type": "json_object"})
            resp = httpx.post(base + "/chat/completions", json=body, **options)
        if resp.status_code != 200:
            hint = {
                401: "Проверьте ключ.",
                403: "Проверьте права на модель.",
                404: "Проверьте адрес и идентификатор модели.",
                429: "Лимит запросов исчерпан. Повторите позже.",
            }
            raise ValueError(
                f"HTTP {resp.status_code}. "
                + hint.get(resp.status_code, "Сервис не подтвердил подключение.")
            )
        if list_only:
            return [
                d["id"]
                for d in resp.json()["data"][:200]
                if isinstance(d.get("id"), str)
                and len(d["id"]) <= 140
                and (not key or key not in d["id"])
                and not d["id"].lower().endswith(("-cloud", ":cloud"))
            ]
        content = resp.json()["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Модель не вернула текст. Проверьте её режим.")
        return True
    except httpx.HTTPError as e:
        raise ValueError(
            "Нет соединения. Проверьте адрес, доступность и запуск сервера моделей."
        ) from e
    except (TypeError, IndexError, KeyError, AttributeError) as e:
        raise ValueError("Сервер не поддерживает ожидаемый формат OpenAI API.") from e


def trusted(request):
    if request.url.scheme == "https" or request.url.hostname in (
        "localhost",
        "127.0.0.1",
        "::1",
        "testserver",
    ):
        return
    origin = os.getenv("ADMIN_HTTPS_ORIGIN", "").rstrip("/")
    if (
        origin
        and origin.startswith("https://")
        and request.headers.get("origin") == origin
        and origin.split("://")[1] == request.headers.get("host")
    ):
        return
    raise HTTPException(
        403, "Для настроек ИИ откройте кабинет через HTTPS или на самом сервере через localhost."
    )


def register(app, private):
    @app.get("/api/settings", dependencies=private)
    def show():
        return safe(load())

    @app.post("/api/settings/models", dependencies=private)
    def models(body: Profile, request: Request):
        trusted(request)
        if body.engine != "campus":
            raise ValueError("Выберите локальный сервер.")
        return {"models": exchange("campus", prepared(body, load()), True)}

    @app.post("/api/settings", dependencies=private)
    def apply(body: Profile, request: Request):
        trusted(request)
        cfg = load()
        engine = body.engine
        url, model, key = connection = prepared(body, cfg)
        if engine != "local":
            exchange(engine, connection)
        with LOCK:
            if load() != cfg:
                raise HTTPException(409, "Настройки уже изменены. Откройте их повторно.")
            if engine == "campus":
                cfg["profiles"][engine] = {"model": model, "base": url, "key": key}
            elif engine in PROVIDERS and body.key.get_secret_value():
                cfg["profiles"][engine] = {"key": key}
            cfg["default"] = engine
            return safe(put("settings", cfg))

    @app.delete("/api/settings/{engine}", dependencies=private)
    def forget(engine: str, request: Request):
        trusted(request)
        if engine not in (*PROVIDERS, "campus"):
            raise HTTPException(404)
        with LOCK:
            cfg = load()
            if engine == "campus":
                cfg["profiles"].pop(engine, None)
            else:
                cfg["profiles"][engine] = {"key": ""}
            if cfg["default"] == engine:
                cfg["default"] = "local"
            return safe(put("settings", cfg))
