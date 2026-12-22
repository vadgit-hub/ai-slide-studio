import os
import secrets
import pytest
from fastapi.testclient import TestClient
from app import app, FAIL, SESSIONS
from store import ROOT


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TEACHER_PASSWORD", secrets.token_urlsafe(24))
    for k in ("ORCAROUTER_API_KEY", "VULTR_INFERENCE_API_KEY", "PUBLIC_URL"):
        monkeypatch.delenv(k, raising=False)
    FAIL.clear()
    SESSIONS.clear()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def teacher(client):
    data = client.post("/api/login", json={"password": os.environ["TEACHER_PASSWORD"]}).json()
    client.headers["authorization"] = "Bearer " + data["token"]
    return client


@pytest.fixture
def example():
    return (ROOT / "examples/example.txt").read_text(encoding="utf-8")


@pytest.fixture
def task(example):
    return {"title": "Помогают ли подсказки ИИ учиться?", "notes": example}
