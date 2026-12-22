import json
import secrets
import httpx
import pytest
import ai_settings as ai
import agents
from store import file


def test_settings_private(client):
    assert client.get("/api/settings").status_code == 401
    assert client.post("/api/settings", json={"engine": "local"}).status_code == 401


def test_key_never_returned(teacher, monkeypatch, task):
    token = secrets.token_urlsafe(30)

    def accept(url, json, headers, **kw):
        assert url.startswith("https://api.orcarouter.ai/v1/")
        assert json["model"] == "deepseek/deepseek-v4.1-flash-1214-free"
        assert headers["Authorization"] == "Bearer " + token
        assert task["notes"] not in str(json)
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    monkeypatch.setattr(ai.httpx, "post", accept)
    resp = teacher.post("/api/settings", json={"engine": "orca", "key": token})
    assert resp.is_success and token not in resp.text and resp.json()["default"] == "orca"
    for path in ("/api/home", "/api/settings"):
        result = teacher.get(path)
        assert token not in result.text and result.json()["keys"]["orca"]
    assert ai.endpoint("orca")[2] == token
    assert not file("settings", ai.CONFIG_ID).stat().st_mode & 0o077
    assert teacher.delete("/api/settings/orca").json()["default"] == "local"
    assert token not in file("settings", ai.CONFIG_ID).read_text()


def test_check_failure_keeps_key_private(teacher, monkeypatch):
    monkeypatch.setattr(
        ai.httpx, "post", lambda *a, **kw: httpx.Response(401, text="private upstream details")
    )
    resp = teacher.post("/api/settings", json={"engine": "orca", "key": secrets.token_urlsafe()})
    assert resp.status_code == 422 and "private upstream" not in resp.text
    assert teacher.get("/api/settings").json()["engines"] == []


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/v1",
        "http://169.254.169.254/v1",
        "http://127.0.0.1:1234/other",
        "http://localhost@outside.example.org/v1",
        "http://localhost:22/v1",
        "file:///etc/hosts",
    ],
)
def test_private_urls_only(url):
    with pytest.raises(ValueError):
        ai.local_url(url)


def test_model_server_and_agent_path(teacher, monkeypatch, task):
    draft = teacher.post("/api/work", json=task).json()

    def listing(url, **kw):
        assert url == "http://127.0.0.1:11434/v1/models" and not kw["trust_env"]
        return httpx.Response(200, json={"data": [{"id": "course-local"}, {"id": "other-cloud"}]})

    monkeypatch.setattr(ai.httpx, "get", listing)
    proposal = {"engine": "campus", "model": "course-local"}
    assert teacher.post("/api/settings/models", json=proposal).json()["models"] == ["course-local"]
    replies = iter(
        [
            {"ok": True},
            {"focus": "Обоснование вывода", "refs": [x["ref"] for x in draft["facts"]]},
            draft["result"],
            {"passed": True, "feedback": "Проверено"},
        ]
    )
    calls = []

    def talk(url, **kw):
        assert url == "http://127.0.0.1:11434/v1/chat/completions"
        assert not kw["trust_env"] and not kw["headers"]
        calls.append(kw["json"]["model"])
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(next(replies))}}]}
        )

    monkeypatch.setattr(ai.httpx, "post", talk)
    assert teacher.post("/api/settings", json=proposal).json()["default"] == "campus"
    result = teacher.post("/api/work", json={**task, "engine": "campus", "consent": True})
    assert result.is_success and len(calls) == 4 and set(calls) == {"course-local"}
    assert teacher.delete("/api/settings/campus").is_success
    with pytest.raises(ValueError):
        agents.endpoint("campus")


def test_new_host_cannot_receive_saved_credential():
    key = secrets.token_urlsafe()
    info = {"profiles": {"campus": {"key": key, "model": "lab", "base": ai.LOCAL_BASE}}}
    assert ai.prepared(ai.Profile(engine="campus", base="http://192.168.10.30:1234/v1"), info)[2] == ""
    assert ai.prepared(ai.Profile(engine="campus"), info)[2] == key
