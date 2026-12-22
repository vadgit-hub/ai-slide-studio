"""One private teacher workspace, public quiz access only via a random invitation."""

import hashlib
import hmac
import mimetypes
import os
import secrets
import time
from collections import defaultdict, deque
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, Request, UploadFile, Depends
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field
from store import ROOT, LOCK, delete, get, put, records
from materials import extract, MAX_BYTES, clean
import ai_settings
import agents
import illustrations
import creative
import specialty as sp

load_dotenv(ROOT / ".env")
app = FastAPI(title=sp.NAME, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/assets", StaticFiles(directory=ROOT / "web"), name="assets")
SESSIONS = {}
FAIL = defaultdict(deque)


@app.exception_handler(RequestValidationError)
async def input_error(_, exc):
    return JSONResponse(
        {
            "detail": "Проверьте длину и формат полей. "
            + ", ".join(" / ".join(map(str, e["loc"][1:])) for e in exc.errors()[:4])
        },
        status_code=422,
    )


@app.exception_handler(ValueError)
async def user_error(_, exc):
    return JSONResponse({"detail": str(exc)[:650]}, status_code=422)


@app.middleware("http")
async def safety(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        size = request.headers.get("content-length", "0" if request.method == "DELETE" else "")
        if not size.isdecimal() or int(size) > MAX_BYTES + 32768:
            return JSONResponse({"detail": "Превышен размер запроса."}, 413)
        origin = request.headers.get("origin", "")
        if origin and origin.split("://")[-1] != request.headers.get("host"):
            return Response(status_code=403)
    r = await call_next(request)
    r.headers["Cache-Control"] = "no-store"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'; img-src 'self' data:"
    )
    return r


@app.get("/")
def index():
    return FileResponse(ROOT / "web/index.html")


@app.get("/health")
def health():
    return {
        "ok": True,
        "module": sp.KIND,
        "configured": len(os.getenv("TEACHER_PASSWORD", "")) >= 12,
    }


class Login(BaseModel):
    password: str = Field(max_length=180)


@app.post("/api/login")
def login(body: Login, request: Request):
    expected = os.getenv("TEACHER_PASSWORD", "")
    if len(expected) < 12:
        raise HTTPException(503, "Создайте .env через python start.py.")
    now = time.monotonic()
    with LOCK:
        tries = FAIL[request.client.host]
        while tries and now - tries[0] > 60:
            tries.popleft()
        if len(tries) >= 10:
            raise HTTPException(429, "Повторите вход через минуту.")
        if not hmac.compare_digest(expected.encode(), body.password.encode()):
            tries.append(now)
            raise HTTPException(401, "Неверный пароль преподавателя.")
        tries.clear()
        for key in list(SESSIONS):
            if SESSIONS[key] < now:
                SESSIONS.pop(key, None)
        token = secrets.token_urlsafe(32)
        SESSIONS[token] = now + 8 * 3600
        return {"token": token}


def teacher(request: Request):
    auth = request.headers.get("authorization", "")
    token = auth.removeprefix("Bearer ")
    if not auth.startswith("Bearer ") or SESSIONS.get(token, 0) < time.monotonic():
        raise HTTPException(401, "Войдите как преподаватель.")
    return token


private = [Depends(teacher)]
ai_settings.register(app, private)


@app.post("/api/logout")
def logout(token=Depends(teacher)):
    SESSIONS.pop(token, None)
    return {"ok": True}


@app.get("/api/home", dependencies=private)
def home():
    return {
        "library": [{k: d[k] for k in ("name", "id", "chars")} for d in records("sources")],
        "works": [
            {k: d[k] for k in ("title", "id", "created", "revision")} for d in records("work")
        ],
        **ai_settings.safe(ai_settings.load()),
        "example": (ROOT / "examples/example.txt").read_text(encoding="utf-8"),
    }


@app.post("/api/sources", dependencies=private)
def upload(file: UploadFile = File(...)):
    name = clean((file.filename or "").replace("\\", "/").split("/")[-1])
    if not 1 <= len(name) <= 130:
        raise ValueError("Сократите имя файла.")
    data = file.file.read(MAX_BYTES + 1)
    rows = extract(name, data)
    digest = hashlib.sha256(data).hexdigest()
    with LOCK:
        saved = records("sources")
        for d in saved:
            if d["digest"] == digest:
                return {"id": d["id"]}
        if len(saved) >= 80:
            raise ValueError("В библиотеке уже 80 файлов.")
        doc = put(
            "sources",
            dict(name=name, rows=rows, chars=sum(len(r["text"]) for r in rows), digest=digest),
        )
        return {"id": doc["id"]}


@app.delete("/api/sources/{uid}", dependencies=private)
def remove_source(uid: str):
    delete("sources", uid)
    return {"ok": True}


@app.post("/api/work", dependencies=private)
def create(body: agents.Request):
    with ai_settings.bind(body.engine):
        return put(
            "work", creative.design(illustrations.add_images(agents.generate(body)), agents.call)
        )


@app.get("/api/work/{uid}", dependencies=private)
def read(uid: str):
    return get("work", uid)


class Edit(BaseModel):
    revision: int
    result: sp.Result


@app.put("/api/work/{uid}", dependencies=private)
def edit(uid: str, body: Edit):
    with LOCK:
        existing = get("work", uid)
        if existing["revision"] != body.revision:
            raise HTTPException(409, "Материал уже изменён. Откройте свежую версию.")
        agents.validate(agents.Request(**existing["options"]), body.result, existing["facts"])
        return put(
            "work",
            {
                **existing,
                "result": body.result.model_dump(),
                "revision": body.revision + 1,
                "trace": [x for x in existing["trace"] if not x.startswith("Преподаватель ·")]
                + ["Преподаватель · сохранена правка. Формат проверен локально."],
            },
        )


@app.delete("/api/work/{uid}", dependencies=private)
def remove_work(uid: str):
    delete("work", uid)
    return {"ok": True}


def attachment(name, content):
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return Response(
        content,
        media_type=mime,
        headers={"Content-Disposition": 'attachment; filename="' + name + '"'},
    )


@app.get("/api/work/{uid}/file/{name}", dependencies=private)
def download(uid: str, name: str):
    work = get("work", uid)
    if name not in [*sp.FILES, "bundle.zip"]:
        raise HTTPException(404)
    result = sp.Result.model_validate(work["result"])
    used = (
        {q.ref for q in result.items} if sp.KIND != "lessons" else {q["ref"] for q in work["facts"]}
    )
    files = sp.export(
        agents.Request(**work["options"]),
        result,
        [r for r in work["facts"] if r["ref"] in used],
        work.get("art", {}),
        work.get("designs", {}),
    )
    if name == "bundle.zip":
        buf = BytesIO()
        with ZipFile(buf, "w", ZIP_DEFLATED) as z:
            for n, content in files.items():
                z.writestr(n, content)
        return attachment(name, buf.getvalue())
    return attachment(name, files[name])


illustrations.register(app, private)
