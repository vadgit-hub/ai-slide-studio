"""Read only teacher-selected text. No external resources, uploads or index."""

from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring
from pypdf import PdfReader

SUPPORTED = {".txt", ".md", ".docx", ".pptx", ".pdf"}
MAX_BYTES = 5 * 1024 * 1024
MAX_CHARS = 55_000


def clean(value):
    return " ".join(re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", value).split())


def office(stream, suffix):
    with ZipFile(stream) as z:
        if len(z.infolist()) > 1000 or sum(i.file_size for i in z.infolist()) > 36 * 1024**2:
            raise ValueError("Слишком большой документ после распаковки.")
        if suffix == ".docx":
            members = ["word/document.xml"]
        else:
            members = sorted(
                (n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                key=lambda n: int(re.search(r"(\d+)\.xml$", n)[1]),
            )
        for i, name in enumerate(members, 1):
            root = fromstring(z.read(name))
            for p in root.iter():
                if p.tag.endswith("}p"):
                    text = clean("".join(el.text or "" for el in p.iter() if el.tag.endswith("}t")))
                    if text:
                        yield (f"слайд {i}" if suffix == ".pptx" else "", text)


def extract(name, content):
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED or not (0 < len(content) <= MAX_BYTES):
        raise ValueError("Нужен непустой TXT, MD, DOCX, PPTX или текстовый PDF до 5 МБ.")
    stream = BytesIO(content)
    rows = []
    try:
        if suffix in (".txt", ".md"):
            rows = [("", clean(s)) for s in content.decode("utf-8-sig").splitlines()]
        elif suffix == ".pdf":
            reader = PdfReader(stream, strict=True)
            if reader.is_encrypted or len(reader.pages) > 60:
                raise ValueError()
            rows = [
                (f"стр. {i}", clean(p.extract_text() or "")) for i, p in enumerate(reader.pages, 1)
            ]
        else:
            rows = list(office(stream, suffix))
    except Exception as exc:
        raise ValueError(
            "Не удалось прочитать файл. Проверьте формат, защиту и размер. Для TXT нужен UTF-8."
        ) from exc
    rows = [{"location": loc or f"абз. {i}", "text": s} for i, (loc, s) in enumerate(rows, 1) if s]
    if not rows:
        raise ValueError(
            "Нет текстового слоя. Для сканов сначала выполните распознавание отдельно."
        )
    if sum(len(r["text"]) for r in rows) > MAX_CHARS or len(rows) > 2000:
        raise ValueError("Разделите материал на части до 55 000 знаков и 2 000 абзацев.")
    return rows


def split_facts(rows):
    for row in rows:
        for sent in re.split(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z0-9])", row["text"]):
            s = clean(sent.strip(" \t#•*"))
            if len(s) < 16:
                continue
            chunks = re.findall(r".{1,235}(?:\s+|$)|.{1,235}", s)
            for part in chunks:
                if len(part.strip()) >= 16:
                    yield {"text": part.strip(), "location": row["location"]}


def evidence(documents, manual):
    sources = list(documents)
    if manual.strip():
        sources.append({"name": "Заметки", "rows": extract("notes.txt", manual.encode())})
    groups = []
    for src in sources:
        fs = list(split_facts(src["rows"]))
        if not fs:
            raise ValueError("В каждом источнике нужно хотя бы одно предложение от 16 знаков.")
        groups.append([{**f, "name": src["name"]} for f in fs])
    total = sum(len(g) for g in groups)
    # Reserve space for each source and sample across the whole file.
    result = []
    for i, group in enumerate(groups):
        k = min(len(group), 96 // len(groups))
        for j in range(k):
            item = group[round(j * (len(group) - 1) / max(1, k - 1))]
            result.append({**item, "ref": len(result) + 1, "doc": i + 1})
    return result, total
