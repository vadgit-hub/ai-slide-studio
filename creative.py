"""Model-directed composition using validated primitives, never executable code."""

import re
from math import isfinite
from pptx.enum.shapes import MSO_SHAPE

SHAPES = dict(
    rect=MSO_SHAPE.RECTANGLE,
    round=MSO_SHAPE.ROUNDED_RECTANGLE,
    oval=MSO_SHAPE.OVAL,
    triangle=MSO_SHAPE.ISOSCELES_TRIANGLE,
    diamond=MSO_SHAPE.DIAMOND,
    chevron=MSO_SHAPE.CHEVRON,
)
FONTS = ("Arial", "Georgia", "Verdana", "Calibri", "Courier New")


def color(v):
    c = str(v).lstrip("#").upper()
    if not re.fullmatch("[0-9A-F]{6}", c):
        raise ValueError("color")
    return c


def luminance(c):
    rgb = [int(c[i : i + 2], 16) / 255 for i in [0, 2, 4]]
    return sum(
        k * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
        for k, v in zip([0.2126, 0.7152, 0.0722], rgb)
    )


def contrast(a, b):
    hi, lo = sorted([luminance(a), luminance(b)], reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def overlap(a, b):
    x, y, w, h = a
    x2, y2, w2, h2 = b
    return (
        max(0, min(x + w, x2 + w2) - max(x, x2))
        * max(0, min(y + h, y2 + h2) - max(y, y2))
        / min(w * h, w2 * h2)
    )


def percent(text):
    found = re.findall(r"(?<![\d.,])(\d{1,3}(?:[.,]\d+)?)\s*%", text)
    if len(found) != 1 or float(found[0].replace(",", ".")) > 100:
        return None
    return found[0]


def check_page(raw, points, has_photo):
    page = {"bg": color(raw["bg"]), "font": raw.get("font", "Arial"), "elements": []}
    if page["font"] not in FONTS:
        page["font"] = "Arial"
    if not 2 <= len(raw["elements"]) <= 30:
        raise ValueError("objects")
    required = {"title", *["p" + str(i + 1) for i in range(len(points))]}
    if has_photo:
        required.add("photo")
    seen = set()
    occupied = []
    surfaces = []
    for e in raw["elements"]:
        if not isinstance(e, list) or len(e) < 5:
            raise ValueError("element")
        k = e[0]
        x, y, w, h = rect = [float(v) for v in e[1:5]]
        if (
            not all(map(isfinite, rect))
            or min(x, y) < 0
            or min(w, h) < 1
            or x + w > 1280.1
            or y + h > 720.1
        ):
            raise ValueError("bounds")
        val = "" if len(e) < 8 else str(e[7]).strip()
        c = color(e[5]) if k != "photo" else "FFFFFF"
        size = 20
        if k in SHAPES:
            if k in ("rect", "round"):
                surfaces.append((rect, c))
        elif re.fullmatch(r"(bar|value)[1-3]", k):
            if not percent(points[int(k[-1]) - 1]):
                continue
        elif k not in required and k != "tag":
            raise ValueError("type")
        if k in required:
            if k in seen:
                raise ValueError("duplicate")
            seen.add(k)
        if k not in SHAPES and not k.startswith("bar"):
            if any(overlap(rect, old) > 0.085 for old in occupied):
                raise ValueError("overlap")
            occupied.append(rect)
            if k != "photo":
                if w < 22 or h < 12:
                    raise ValueError("text space")
                if k == "tag" and (len(val) > 52 or not val or re.search(r"[\x00-\x1f]|://", val)):
                    raise ValueError("tag")
                size = max(12, min(78, int(e[6]))) if len(e) > 6 else 20
                bg = page["bg"]
                for surface, fill in surfaces:
                    a, b, sw, sh = surface
                    if a <= x + w * 0.5 <= a + sw and b <= y + h * 0.5 <= b + sh:
                        bg = fill
                if contrast(c, bg) < 3.05:
                    c = max(("111627", "FFFFFF"), key=lambda v: contrast(bg, v))
        page["elements"].append([k, x, y, w, h, c, size, val])
    if seen != required:
        raise ValueError("missing objects")
    return page


def design(work, call):
    opt = work["options"]
    if opt["engine"] == "local" or not opt.get("design"):
        return work
    items = work["result"]["items"]
    pages = {}
    # Limit the size of one response for long presentations.
    for start in range(0, len(items), 6):
        group = items[start : start + 6]
        brief = [
            {
                "title": s["heading"],
                "points": s["points"],
                "photo": str(start + i) in work.get("art", {}),
                "number": start + i + 1,
            }
            for i, s in enumerate(group)
        ]
        try:
            raw = call(
                opt["engine"],
                "designer",
                {
                    "slides": brief,
                    "count": len(items),
                    "style": opt["style"],
                    "instruction": "При auto изобрети единый стиль. Верни по одной странице на каждый слайд в переданном порядке.",
                    "previous": pages.get(str(start - 1), {}).get("bg", ""),
                },
                7900,
            )
            seq = raw["pages"]
            if not isinstance(seq, list) or len(seq) != len(group):
                continue
        except (KeyError, ValueError, TypeError):
            continue
        missing = []
        for i, block in enumerate(brief):
            try:
                pages[str(start + i)] = check_page(seq[i], block["points"], block["photo"])
            except (
                TypeError,
                KeyError,
                AttributeError,
                IndexError,
                ValueError,
                OverflowError,
            ) as exc:
                missing.append((i, str(exc)[:65]))
        if missing:
            try:
                fixed = call(
                    opt["engine"],
                    "designer",
                    {
                        "slides": [brief[i] for i, _ in missing],
                        "errors": [msg for _, msg in missing],
                        "instruction": "Заново спроектируй только эти слайды. Учитывай порядок массива, включи title и все тезисы вплоть до p3 при трёх тезисах. Располагай числовые показатели в двух колонках с равной шкалой полос, третий тезис можно дать ниже на всю ширину. Не пересекай текстовые блоки даже краями. Фон и акценты согласуй с общей палитрой.",
                        "palette": [v["bg"] for v in pages.values()][:4],
                        "style": opt["style"],
                    },
                    6400,
                )
                for (i, _), page in zip(missing, fixed["pages"]):
                    try:
                        pages[str(start + i)] = check_page(
                            page, brief[i]["points"], brief[i]["photo"]
                        )
                    except (
                        TypeError,
                        KeyError,
                        AttributeError,
                        IndexError,
                        ValueError,
                        OverflowError,
                    ):
                        continue
            except (KeyError, ValueError, TypeError):
                continue
    work["designs"] = pages
    work["trace"].append(
        f"Дизайнер · индивидуальная композиция на {len(pages)} из {len(items)} слайдов."
    )
    return work


def content(kind, slide, extra):
    if kind == "title":
        return slide.heading
    if kind.startswith("p"):
        return slide.points[int(kind[1]) - 1]
    if kind.startswith("value"):
        v = percent(slide.points[int(kind[-1]) - 1])
        return v + " %" if v else ""
    return extra


def render(s, page, slide, photo):
    from specialty import shape, box, photograph
    from pptx.dml.color import RGBColor

    bg = s.background.fill
    bg.solid()
    bg.fore_color.rgb = RGBColor.from_string(page["bg"])

    def layer(e):
        return 0 if e[0] in SHAPES else 1 if e[0] == "photo" or e[0].startswith("bar") else 2

    for k, x, y, w, h, c, pt, extra in sorted(page["elements"], key=layer):
        x, y, w, h = [v / 96 for v in (x, y, w, h)]
        if k == "photo":
            photograph(s, photo, x, y, w, h)
        elif k in SHAPES:
            shape(s, x, y, w, h, c, SHAPES[k])
        elif k.startswith("bar"):
            v = percent(slide.points[int(k[-1]) - 1])
            if v and float(v.replace(",", ".")) > 0:
                shape(s, x, y, w * float(v.replace(",", ".")) / 100, h, c)
        else:
            title = k == "title" or k.startswith("value")
            text = content(k, slide, extra)
            if (
                k.startswith("p")
                and any(t[0] == "value" + k[1:] for t in page["elements"])
                and percent(text)
            ):
                text = re.sub(
                    r"\s+(\d+(?:[.,]\d+)?)\s*%", lambda match: " " + match[1] + "\u00a0%", text
                )
            box(
                s,
                x,
                y,
                w * (0.92 if title and page["font"] == "Georgia" else 1),
                h,
                text,
                pt,
                c,
                title or k == "tag",
                page["font"] if title else "Arial",
            )
