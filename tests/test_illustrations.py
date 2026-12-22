import copy
from base64 import b64encode
from io import BytesIO
from PIL import Image
import pytest
import httpx
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from docx import Document
import creative
import illustrations
import agents
import specialty as sp


def photo():
    buf = BytesIO()
    Image.new("RGB", (700, 480), "#357591").save(buf, "JPEG")
    return {
        "title": "Practice",
        "creator": "Author",
        "license": "CC0",
        "url": "https://commons.wikimedia.org/wiki/Example",
        "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "query": "library",
        "image": b64encode(buf.getvalue()).decode(),
    }


def test_new_search_and_offline_export(teacher, monkeypatch, task):
    calls = []

    def select(query, excluded):
        calls.append(query)
        return photo()

    monkeypatch.setattr(illustrations, "lookup", select)
    work = teacher.post("/api/work", json=task).json()
    assert not calls
    path = "/api/work/" + work["id"]
    payload = dict(query="books", revision=1, consent=False)
    assert teacher.post(path + "/image/0", json=payload).status_code == 422
    assert not calls
    payload["consent"] = True
    work = teacher.post(path + "/image/0", json=payload).json()
    assert teacher.post(path + "/image/0", json=payload).status_code == 409
    assert work["revision"] == 2
    data = teacher.get(path + "/file/slides.pptx").content
    slide = Presentation(BytesIO(data)).slides[0]
    assert sum(s.shape_type == MSO_SHAPE_TYPE.PICTURE for s in slide.shapes) == 1
    assert photo()["url"] in slide.notes_slide.notes_text_frame.text
    doc = Document(BytesIO(teacher.get(path + "/file/speech.docx").content))
    assert photo()["license_url"] in "\n".join(p.text for p in doc.paragraphs)
    assert calls == ["books"]
    work["result"]["items"][0]["show_photo"] = False
    assert teacher.put(path, json={"revision": 2, "result": work["result"]}).is_success
    s = Presentation(BytesIO(teacher.get(path + "/file/slides.pptx").content)).slides[0]
    assert not any(sh.shape_type == MSO_SHAPE_TYPE.PICTURE for sh in s.shapes)


def test_safe_photo_hosts():
    for url in [
        "https://upload.wikimedia.org.example.org/a",
        "http://upload.wikimedia.org/a",
        "https://127.0.0.1/x",
        "file:///tmp/x",
        "https://cdn.stocksnap.io@localhost/a",
    ]:
        assert not illustrations.safe_url(url, illustrations.ALLOWED)
    assert illustrations.safe_url("https://upload.wikimedia.org/a.jpg", illustrations.ALLOWED)
    assert illustrations.credits({"license": "by-nc"}) is None
    with pytest.raises(OSError):
        illustrations.jpeg(b"broken")


def test_validated_design_and_retry(task):
    work = agents.generate(agents.Request(**task))
    work["options"].update(engine="orca", design=True)
    pages = []
    for item in work["result"]["items"]:
        p = {
            "bg": "FFFFFF",
            "font": "Arial",
            "elements": [["title", 60, 40, 1100, 150, "FFFFFF", 35]],
        }
        for n in range(len(item["points"])):
            p["elements"].append([f"p{n + 1}", 60, 230 + n * 130, 1060, 100, "121212", 21])
        pages.append(p)
    bad = copy.deepcopy(pages)
    bad[0]["elements"][1][2] = 40
    answers = iter([{"pages": bad}, {"pages": [pages[0]]}])
    creative.design(work, lambda *a: next(answers))
    assert len(work["designs"]) == sp.DEFAULT
    assert work["designs"]["0"]["elements"][0][5] != "FFFFFF"
    job = agents.Request(**work["options"])
    result = sp.Result(**work["result"])
    result_zip = sp.export(job, result, [], {}, work["designs"])
    pptx = Presentation(BytesIO(result_zip["slides.pptx"]))
    assert all(
        any(s.has_text_frame and s.text == q.heading for s in slide.shapes)
        for q, slide in zip(result.items, pptx.slides)
    )
    with pytest.raises(ValueError):
        creative.check_page(bad[0], result.items[0].points, False)


def test_generate_even_if_network_fails(teacher, monkeypatch, task):
    def offline(*a, **kw):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(illustrations.httpx.Client, "get", offline)
    r = teacher.post("/api/work", json={**task, "pictures": True})
    assert r.is_success and not r.json()["art"]


@pytest.mark.parametrize("theme", sp.PALETTES)
def test_themes_render(theme, task):
    job = agents.Request(**task, style=theme)
    w = agents.generate(job)
    result = sp.Result(**w["result"])
    result.items[2].layout = "data"
    result.items[2].points = ["Результат 84 %", "Результат 72 %", "Сравните"]
    files = sp.export(job, result, w["facts"], {"0": photo()})
    assert len(Presentation(BytesIO(files["slides.pptx"])).slides) == job.count
