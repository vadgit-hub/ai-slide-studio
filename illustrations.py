"""Public images with attribution. Only the search terms leave this process."""

from base64 import b64encode, b64decode
from io import BytesIO
import re
from urllib.parse import urlsplit
from concurrent.futures import ThreadPoolExecutor
import httpx
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from fastapi import HTTPException
from store import get, put, LOCK
from materials import clean

AGENT = "AI-Slide-Studio/1.0 (https://github.com/vadgit-hub/ai-slide-studio)"
ALLOWED = {
    "cdn.stocksnap.io",
    "upload.wikimedia.org",
    "live.staticflickr.com",
    "images.rawpixel.com",
}
SEARCH = "https://api.openverse.org/v1/images/"
LICENSES = {"cc0": "CC0", "by": "CC BY", "pdm": "Public Domain Mark"}
LIMIT = 6 * 1024**2
TOPICS = [
    (
        "искусствен|нейросет|подсказ|\\bии\\b|алгоритм",
        ["students laptop", "computer keyboard", "writing notes", "team discussion"],
    ),
    ("эконом|бизнес|маркет|финанс", ["business office", "financial graph", "accounting"]),
    (
        "биолог|клетк|генет|микроскоп",
        ["biology microscope", "biology laboratory", "microscope slide"],
    ),
    ("эколог|природ|растен|климат", ["green forest", "nature landscape", "green leaf"]),
    (
        "математ|статист|вероятност|данны",
        ["mathematics chalkboard", "calculator paper", "data analysis"],
    ),
    ("хими|молекул", ["chemistry laboratory", "glass beakers", "laboratory scientist"]),
    ("медиц|здоров|анатом", ["medical stethoscope", "medical laboratory", "doctor desk"]),
    ("истори|литератур|философ", ["antique books", "library shelves", "historical manuscript"]),
    ("физик|энерг|электри", ["physics experiment", "electrical circuit", "physics laboratory"]),
    (
        "архитектур|строитель",
        ["architecture building", "architecture plans", "modern architecture"],
    ),
    (
        "программ|кодир|информат|компьютер",
        ["computer code", "computer keyboard", "computer screen"],
    ),
    ("язык|лингвист|текст", ["open book", "library books", "writing notes"]),
    ("географ|регион", ["world map", "landscape mountains", "atlas book"]),
]


def terms(text):
    return " ".join(re.findall(r"[A-Za-zА-Яа-яЁё]{2,24}", text)[:5])[:70].strip()


def fallback(title, n):
    for pattern, choices in TOPICS:
        if re.search(pattern, title, re.I):
            return choices[n % len(choices)]
    return ("lecture hall", "student notebook", "university library", "study group")[n % 4]


def safe_url(url, hosts):
    if not isinstance(url, str) or len(url) > 720 or any(c in url for c in "\r\n\\"):
        return False
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc in hosts and parsed.path.startswith("/")


def jpeg(raw):
    if len(raw) > LIMIT:
        raise ValueError("Image too large")
    with Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as img:
        w, h = img.size
        if w * h > 26_000_000 or min(w, h) < 340 or max(w, h) / min(w, h) > 3.2:
            raise ValueError("Image dimensions")
        img.draft("RGB", (1500, 1100))
        thumb = ImageOps.exif_transpose(img)
        thumb.thumbnail((1500, 1380), Image.Resampling.LANCZOS)
        thumb = thumb.convert("RGB")
        out = BytesIO()
        thumb.save(out, "JPEG", quality=88)
        return b64encode(out.getvalue()).decode("ascii")


def credits(m):
    license_id = m.get("license", "")
    link = m.get("foreign_landing_url", "")
    copyright_url = m.get("license_url", "").replace("http://", "https://", 1)
    if not safe_url(
        link,
        {
            "stocksnap.io",
            "commons.wikimedia.org",
            "www.flickr.com",
            "flickr.com",
            "www.rawpixel.com",
        },
    ):
        return None
    if not safe_url(copyright_url, {"creativecommons.org", "www.creativecommons.org"}):
        return None
    if (
        license_id not in LICENSES
        or m.get("mature")
        or (license_id == "by" and not m.get("creator"))
    ):
        return None
    return dict(
        url=link,
        license_url=copyright_url,
        title=clean(str(m.get("title") or "Иллюстрация"))[:105],
        creator=clean(str(m.get("creator") or "Автор не указан"))[:100],
        license=LICENSES[license_id] + " " + clean(str(m.get("license_version") or ""))[:10],
    )


def lookup(query, exclude):
    q = terms(query)
    if not q:
        return None
    try:
        with httpx.Client(
            timeout=httpx.Timeout(8, connect=4),
            follow_redirects=False,
            headers={"User-Agent": AGENT},
        ) as client:
            response = client.get(
                SEARCH,
                params={
                    "q": q,
                    "license": "cc0,by,pdm",
                    "size": "large",
                    "page_size": 16,
                    "mature": "false",
                },
            )
            response.raise_for_status()
            options = response.json()["results"]
            # Keep source relevance, favouring openly licensed photographs.
            candidates = []
            for rank, m in enumerate(options):
                meta = credits(m)
                url = m.get("url", "")
                if not meta or meta["url"] in exclude or not safe_url(url, ALLOWED):
                    continue
                if any(
                    x in (meta["title"] + " " + url).lower()
                    for x in [
                        "screenshot",
                        "logo",
                        "nude",
                        "naked",
                        ".svg",
                        ".gif",
                        "stickers",
                        "password",
                        "accommodation",
                        "poster",
                        "color chart",
                    ]
                ):
                    continue
                score = (
                    rank
                    + (0 if m.get("license") == "cc0" else 3)
                    - (5 if m.get("source") in ("stocksnap", "rawpixel") else 0)
                )
                candidates.append((score, meta, url))
            for _, meta, url in sorted(candidates, key=lambda x: x[0])[:4]:
                try:
                    with client.stream("GET", url) as r:
                        r.raise_for_status()
                        if not r.headers.get("content-type", "").startswith("image/"):
                            continue
                        if int(r.headers.get("content-length", 0)) > LIMIT:
                            continue
                        raw = bytearray()
                        for block in r.iter_bytes(chunk_size=65536):
                            raw.extend(block)
                            if len(raw) > LIMIT:
                                raise ValueError()
                        data = jpeg(raw)
                    return {**meta, "query": q, "image": data}
                except (httpx.HTTPError, ValueError, OSError, Image.DecompressionBombError):
                    continue
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        return None
    return None


def add_images(work):
    opt = work["options"]
    if not opt.get("pictures"):
        return work
    items = work["result"]["items"]
    candidates = [
        0,
        *[i for i, item in enumerate(items[1:-1], 1) if item["layout"] in ("image", "quote")],
        len(items) - 1,
    ]
    wanted = min(len(items), max(3, (len(items) + 1) // 2))
    for idx in sorted(
        range(1, len(items) - 1), key=lambda i: (items[i]["layout"] not in ("auto", "cards"), i % 2)
    ):
        if len(candidates) >= wanted:
            break
        candidates.append(idx)
    candidates = sorted(candidates[:6])
    pictures = {}

    def fetch(args):
        n, idx = args
        q = (
            terms(opt.get("keywords", ""))
            or terms(items[idx]["image_query"])
            or fallback(opt["title"], n)
        )
        return idx, lookup(q, set())

    taken = set()
    with ThreadPoolExecutor(max_workers=3) as pool:
        for idx, img in pool.map(fetch, enumerate(candidates)):
            if img and img["url"] in taken:
                img = lookup(img["query"], taken)
            if img:
                pictures[str(idx)] = img
                taken.add(img["url"])
    work["art"] = pictures
    return work


def image_file(photo):
    return BytesIO(b64decode(photo["image"], validate=True))


class Search(BaseModel):
    query: str = Field(min_length=2, max_length=70)
    revision: int
    consent: bool = Field(strict=True)


def register(app, private):
    @app.post("/api/work/{uid}/image/{n}", dependencies=private)
    def replace(uid: str, n: int, body: Search):
        if not body.consent:
            raise ValueError("Подтвердите поиск фотографии.")
        work = get("work", uid)
        if work["revision"] != body.revision:
            raise HTTPException(409, "Работа уже изменена. Снова откройте её.")
        if not 0 <= n < len(work["result"]["items"]):
            raise HTTPException(404)
        image = lookup(body.query, {v["url"] for v in work.get("art", {}).values()})
        if not image:
            raise ValueError("Фото не найдено. Попробуйте два других ключевых слова на английском.")
        with LOCK:
            work = get("work", uid)
            if work["revision"] != body.revision:
                raise HTTPException(409, "Работа изменилась во время поиска.")
            work.setdefault("art", {})[str(n)] = image
            item = work["result"]["items"][n]
            item["show_photo"] = True
            item["image_query"] = image["query"]
            work["revision"] += 1
            return put("work", work)
