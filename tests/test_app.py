from io import BytesIO
from zipfile import ZipFile
import copy
import httpx
import json
import pytest
import secrets
from docx import Document
from pptx import Presentation
from materials import extract
import agents
import specialty as sp


def test_login_logout(client, task):
    assert client.get("/health").json()["configured"]
    assert client.get("/").status_code == 200
    assert client.get("/api/home").status_code == 401
    assert client.post("/api/work", json=task).status_code == 401
    assert client.post("/api/login", json={"password": "bad"}).status_code == 401
    assert (
        client.post("/api/login", json={}, headers={"origin": "https://example.org"}).status_code
        == 403
    )
    assert client.get("/assets/../.env").status_code == 404


def test_session_ends(teacher):
    home = teacher.get("/api/home")
    assert home.json()["engines"] == [] and "no-store" in home.headers["cache-control"]
    assert teacher.post("/api/logout").is_success
    assert teacher.get("/api/home").status_code == 401


def test_files_archive_and_export(teacher, example):
    raw = example.encode()

    def upload(name, data):
        r = teacher.post("/api/sources", files={"file": (name, data)})
        assert r.is_success, r.text
        return r.json()["id"]

    one = upload("Конспект.txt", raw)
    assert upload("Дубликат.md", raw) == one
    doc = Document()
    doc.add_paragraph("Вывод должен подкрепляться проверяемым примером из материала.")
    buff = BytesIO()
    doc.save(buff)
    two = upload("Программа.docx", buff.getvalue())
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[0])
    slide.shapes.title.text = "Выделите ограничения и проверьте каждое число."
    buff = BytesIO()
    deck.save(buff)
    three = upload("Лекция.pptx", buff.getvalue())
    assert len(teacher.get("/api/home").json()["library"]) == 3
    r = teacher.post("/api/work", json={"title": "Оценка выводов ИИ", "sources": [one, two, three]})
    assert r.is_success, r.text
    data = r.json()
    assert {f["doc"] for f in data["facts"]} == {1, 2, 3}
    assert "notes" not in data["options"] and len(data["trace"]) == 3
    items = data["result"]["items"]
    assert len(items) == sp.DEFAULT
    path = "/api/work/" + data["id"]
    assert teacher.get(path).json() == data
    assert teacher.delete("/api/sources/" + one).is_success
    assert teacher.get(path + "/file/.env").status_code == 404
    with ZipFile(BytesIO(teacher.get(path + "/file/bundle.zip").content)) as z:
        assert set(z.namelist()) == set(sp.FILES)
        for file in sp.FILES:
            single = teacher.get(path + "/file/" + file)
            assert single.is_success and file in single.headers["content-disposition"]
            assert len(extract(file, z.read(file))) > 0
            if file.endswith(".pptx"):
                pptx = Presentation(BytesIO(z.read(file)))
                assert [s.notes_slide.notes_text_frame.text for s in pptx.slides] == [
                    i["notes"] for i in items
                ]
                speech = Document(BytesIO(z.read("speech.docx")))
                assert all(i["notes"] in [p.text for p in speech.paragraphs] for i in items)
            else:
                assert Document(BytesIO(z.read(file))).paragraphs
    if sp.KIND == "lessons":
        assert sum(u["minutes"] for u in items) == data["options"]["minutes"]
    assert teacher.delete(path).is_success
    assert teacher.get(path).status_code == 404


def test_revise_and_reject_bad_citations(teacher, task):
    work = teacher.post("/api/work", json=task).json()
    path = "/api/work/" + work["id"]
    edit = {"result": work["result"], "revision": 1}
    bad = copy.deepcopy(edit)
    bad["result"]["items"][0]["ref"] = 9999
    assert teacher.put(path, json=bad).status_code == 422
    bad = copy.deepcopy(edit)
    first = bad["result"]["items"][0]
    if sp.KIND == "quiz":
        first["points"][0] = first["points"][1]
    elif sp.KIND == "lessons":
        first["minutes"] += 1
    else:
        first["notes"] = "!"
    assert teacher.put(path, json=bad).status_code == 422
    edit["result"]["items"][0]["heading"] = "Зачем нужна независимая оценка?"
    assert teacher.put(path, json=edit).json()["revision"] == 2
    assert teacher.put(path, json=edit).status_code == 409
    assert teacher.get(path).json()["result"] == edit["result"]


@pytest.mark.parametrize(
    "filename,content",
    [
        ("test.zip", b"data"),
        ("bad.txt", b"\xff"),
        ("empty.md", b" "),
        ("bad.docx", b"n/a"),
        ("scan.pdf", b""),
    ],
)
def test_bad_files(teacher, filename, content):
    assert teacher.post("/api/sources", files={"file": (filename, content)}).status_code == 422


def test_no_accidental_external_calls(teacher, task, monkeypatch):
    def fail(*a, **kw):
        pytest.fail("Unexpected network request")

    monkeypatch.setattr(agents.httpx, "post", fail)
    assert teacher.post("/api/work", json={"title": "Проверка ИИ"}).status_code == 422
    assert teacher.post("/api/work", json={**task, "count": sp.MAX + 1}).status_code == 422
    for extra in [
        {"engine": "orca", "consent": True},
        {"engine": "other", "consent": True},
        {"engine": "vultr"},
    ]:
        assert teacher.post("/api/work", json={**task, **extra}).status_code == 422
    monkeypatch.setenv("ORCAROUTER_API_KEY", secrets.token_urlsafe())
    assert teacher.post("/api/work", json={**task, "engine": "orca"}).status_code == 422
    assert teacher.post("/api/work", json=task).is_success


@pytest.mark.parametrize("provider", ["orca", "vultr"])
def test_model_handoff_and_reviewer_retry(teacher, task, monkeypatch, provider):
    local = teacher.post("/api/work", json=task).json()
    draft = local["result"]
    token = secrets.token_urlsafe()
    env, host, model = agents.PROVIDERS[provider]
    monkeypatch.setenv(env, token)
    plan = {"focus": "Проверка причинного вывода", "refs": [q["ref"] for q in local["facts"]]}
    replies = iter(
        [
            plan,
            draft,
            {"passed": False, "feedback": "Обоснуй ответ."},
            draft,
            {"passed": True, "feedback": "Проверено."},
        ]
    )
    calls = []

    def mock(url, headers, json, **kw):
        assert url == host + "/chat/completions" and headers["Authorization"] == "Bearer " + token
        assert json["model"] == model and model.endswith("free")
        assert token not in str(json)
        calls.append(json["messages"])
        return httpx.Response(
            200, json={"choices": [{"message": {"content": encode(next(replies))}}]}
        )

    encode = json.dumps
    monkeypatch.setattr(agents.httpx, "post", mock)
    resp = teacher.post("/api/work", json={**task, "engine": provider, "consent": True})
    assert resp.is_success, resp.text
    assert len(calls) == 5 and "Обоснуй" in calls[3][1]["content"]
    assert "предыдущий проект" in calls[3][1]["content"]
    assert token not in resp.text and len(set(call[0]["content"] for call in calls)) == 3


def test_quota_no_paid_fallback(teacher, task, monkeypatch):
    monkeypatch.setenv("ORCAROUTER_API_KEY", secrets.token_urlsafe())
    calls = []

    def fake(*args, **kwargs):
        calls.append(kwargs["json"]["model"])
        return httpx.Response(429, text="upstream text")

    monkeypatch.setattr(agents.httpx, "post", fake)
    resp = teacher.post("/api/work", json={**task, "engine": "orca", "consent": True})
    assert resp.status_code == 422 and "429" in resp.text
    assert "upstream text" not in resp.text and calls == ["deepseek/deepseek-v4.1-flash-1214-free"]
    assert not teacher.get("/api/home").json()["works"]
