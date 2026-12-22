"""Coordinator, evidence selection, writing and independent review."""

import json
import re
import threading
import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from materials import evidence
from store import ROOT, get
import specialty as sp

from ai_settings import PROVIDERS as PROVIDERS, endpoint

SLOTS = threading.BoundedSemaphore(2)


class Request(sp.PresentationOptions):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=3, max_length=95)
    audience: str = Field(default="Студенты первого курса", min_length=2, max_length=100)
    notes: str = Field(default="", max_length=18000)
    sources: list[str] = Field(default_factory=list, max_length=6)
    count: int = Field(default=sp.DEFAULT, ge=sp.MIN, le=sp.MAX)
    minutes: int = Field(default=sp.TIME, ge=5, le=240)
    engine: str = "local"
    consent: bool = Field(default=False, strict=True)


class Plan(BaseModel):
    focus: str = Field(min_length=4, max_length=1100)
    refs: list[int] = Field(max_length=32)


class Report(BaseModel):
    passed: bool = Field(strict=True)
    feedback: str = Field(min_length=2, max_length=1600)


def instruction(name):
    return (ROOT / "roles" / (name + ".md")).read_text(encoding="utf-8").strip()


def call(engine, role, task, limit=4500):
    base, model, key = endpoint(engine)
    system = instruction(role) + "\n" + (ROOT / "skills/grounding.md").read_text(encoding="utf-8")
    payload = {
        "model": model,
        "temperature": 0.25,
        "max_tokens": limit,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(task, ensure_ascii=False)},
        ],
    }
    if engine == "orca":
        payload.update(thinking={"type": "disabled"}, response_format={"type": "json_object"})
    try:
        res = httpx.post(
            base + "/chat/completions",
            headers={"Authorization": "Bearer " + key} if key else {},
            json=payload,
            timeout=320 if engine == "campus" else 155,
            trust_env=engine != "campus",
        )
        if res.status_code != 200:
            hint = {
                401: "Проверьте ключ.",
                402: "Бесплатный доступ недоступен.",
                403: "Провайдер отклонил запрос.",
                404: "Нет доступного маршрута модели.",
                429: "Исчерпан лимит, повторите позже.",
            }
            raise ValueError(
                f"API · HTTP {res.status_code}. "
                + hint.get(res.status_code, "Сервис не выполнил запрос.")
                + " Платные модели не подключаются."
            )
        choice = res.json()["choices"][0]
        if choice.get("finish_reason") == "length":
            raise ValueError(
                "Исчерпан размер ответа модели. Сократите текст, время или число элементов."
            )
        text = choice["message"]["content"]
        if not isinstance(text, str) or len(text) > 80000:
            raise TypeError
        text = re.sub(r"^<think>.*?</think>", "", text.strip(), flags=re.S).strip()
        text = re.sub(
            r"^" + chr(96) + r"{3}(?:json)?\s*|\s*" + chr(96) + r"{3}$", "", text, flags=re.I
        )
        obj = json.loads(text)
        if not isinstance(obj, dict):
            raise TypeError
        return obj
    except httpx.HTTPError as exc:
        raise ValueError(
            "Сеть недоступна или превышено время ожидания модели. Повторите запрос позже."
        ) from exc
    except (IndexError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError(
            "Внешняя модель не вернула корректный JSON. Повторите запрос или выберите локальный режим."
        ) from exc


def choose(facts, n):
    pools = {}
    for f in facts:
        pools.setdefault(f["doc"], []).append(f)
    out = []
    while len(out) < n and any(pools.values()):
        for p in pools.values():
            if p and len(out) < n:
                out.append(p.pop(0))
    return out


class Analyst:
    def run(self, req, facts, brief):
        if req.engine == "local":
            return req.title, choose(facts, max(3 * req.count, 12))
        report = Plan.model_validate(
            call(
                req.engine,
                "analyst",
                {
                    "задание": brief,
                    "материалы": facts,
                    "формат": {
                        "focus": "цель занятия до 400 знаков",
                        "refs": "список целых ref из материалов, максимум 32, пусто только без материалов",
                    },
                },
                1600,
            )
        )
        byid = {f["ref"]: f for f in facts}
        if any(n not in byid for n in report.refs):
            raise ValueError("Аналитик сослался на отсутствующий фрагмент. Повторите запрос.")
        chosen = [byid[n] for n in dict.fromkeys(report.refs)]
        have = {f["doc"] for f in chosen}
        for f in facts:
            if f["doc"] not in have:
                chosen.append(f)
                have.add(f["doc"])
        return report.focus, chosen


class Author:
    def run(self, req, context, correction):
        if req.engine == "local":
            return sp.offline(req, context["фрагменты"])
        raw = call(
            req.engine,
            "author",
            {
                **context,
                "исправить": correction,
                "формат": sp.SCHEMA,
                "инструкция": (ROOT / "skills/product.md").read_text(encoding="utf8"),
            },
            6800,
        )
        # Some providers translate the wrapper. Keep the same strict item validation.
        if "items" not in raw:
            arrays = [v for v in raw.values() if isinstance(v, list)]
            if len(arrays) == 1:
                raw = {"items": arrays[0]}
        return sp.Result.model_validate(raw)


def validate(req, result, facts):
    allowed = {q["ref"] for q in facts} or {0}
    if any(i.ref not in allowed for i in result.items):
        raise ValueError("Неизвестный номер источника.")
    if any(
        re.search(r"[\x00-\x08\x0b-\x1f]", v)
        for itm in result.items
        for value in itm.model_dump().values()
        for v in (value if isinstance(value, list) else [value])
        if isinstance(v, str)
    ):
        raise ValueError("В тексте обнаружены управляющие символы.")
    sp.check(req, result)


class Reviewer:
    def run(self, req, result, context):
        validate(req, result, context["фрагменты"])
        if req.engine == "local":
            return Report(passed=True, feedback=sp.CHECK)
        return Report.model_validate(
            call(
                req.engine,
                "reviewer",
                {
                    **context,
                    "проект": result.model_dump(),
                    "формат": {
                        "passed": "true или false",
                        "feedback": "краткое замечание и способ исправления, до 600 символов",
                    },
                },
                1800,
            )
        )


def generate(req):
    if any(re.search(r"[\x00-\x1f]", v) for v in (req.title, req.audience)):
        raise ValueError("Уберите переводы строк и управляющие символы.")
    if req.engine != "local":
        if not req.consent:
            raise ValueError("Подтвердите отправку обезличенного текста выбранному провайдеру.")
        endpoint(req.engine)
    if len(set(req.sources)) != len(req.sources):
        raise ValueError("Источник выбран дважды.")
    docs = [get("sources", uid) for uid in req.sources]
    facts, total = evidence(docs, req.notes)
    if not facts and (req.engine == "local" or sp.REQUIRE_SOURCE):
        raise ValueError("Добавьте конспект или выберите материал в архиве.")
    brief = {
        "тема": req.title,
        "аудитория": req.audience,
        "минут": req.minutes,
        "количество": req.count,
        "продукт": sp.PRODUCT,
    }
    brief["оформление"] = req.style
    data = [{"ref": f["ref"], "text": f["text"], "doc": f["doc"]} for f in facts]
    if not SLOTS.acquire(blocking=False):
        raise ValueError("Оба места заняты. Повторите позже.")
    try:
        focus, selected = Analyst().run(req, data, brief)
        trace = [f"Аналитик · отобрано фрагментов {len(selected)} из {total}"]
        context = {"задача": brief, "цель": focus, "фрагменты": selected}
        correction = ""
        for step in (1, 2):
            try:
                output = Author().run(req, context, correction)
                trace.append(sp.AUTHOR + f" · версия {step}")
                report = Reviewer().run(req, output, context)
            except ValidationError as exc:
                correction = "Проверь формат и ограничения полей " + str(
                    [(e["loc"], e["type"]) for e in exc.errors()][:5]
                )
                if step == 2 or req.engine == "local":
                    raise ValueError(
                        "Проверьте длину полей. Структура материала не прошла проверку."
                    ) from exc
                continue
            except ValueError as exc:
                if req.engine == "local" or step == 2 or str(exc).startswith(("API", "Сеть")):
                    raise
                correction = str(exc)
                continue
            if report.passed:
                break
            context["предыдущий проект"] = output.model_dump()
            correction = report.feedback
            trace.append("Рецензент вернул материал на доработку.")
        if not report.passed:
            raise ValueError("Нужна правка исходного задания. " + report.feedback)
        trace.append("Рецензент · " + report.feedback)
        refs = {x["ref"] for x in selected}
        return {
            "title": req.title,
            "options": req.model_dump(exclude={"notes", "consent"}),
            "result": output.model_dump(),
            "facts": [f for f in facts if f["ref"] in refs],
            "trace": trace,
            "revision": 1,
        }
    except ValidationError as exc:
        raise ValueError("Аналитик не смог выделить структуру материала.") from exc
    finally:
        SLOTS.release()
