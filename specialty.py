from typing import Annotated, Literal
import re
from illustrations import image_file
from pydantic import BaseModel, Field, StringConstraints
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR
from pptx.dml.color import RGBColor
from typeset import document, save, appendix
from identity import NAME, KIND, PORT

__all__ = ["NAME", "KIND", "PORT"]
MIN, MAX, DEFAULT, TIME = 4, 12, 6, 6
AUTHOR = "Автор презентации"
PRODUCT = (
    "Презентация с текстом выступления. Количество включает титульный и заключительный слайды."
)
REQUIRE_SOURCE = False
FILES = {"slides.pptx": "Слайды PowerPoint", "speech.docx": "Текст выступления"}
CHECK = "Проверены число слайдов, уникальность заголовков, заметки и ссылки."
SCHEMA = {
    "theme": "studio, journal, night, nature, amber или plum",
    "items": [
        {
            "layout": "cover, image, comparison, steps, diagram, data, cards, quote или conclusion",
            "image_query": "2–4 английских слова для поиска предметной фотографии",
            "heading": "заголовок до 68 символов",
            "points": ["1–3 коротких тезиса до 105 символов каждый"],
            "notes": "текст речи 30–1300 символов",
            "ref": 1,
        }
    ],
}
Point = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=105)]

Theme = Literal["auto", "studio", "journal", "night", "nature", "amber", "plum"]
Layout = Literal[
    "auto",
    "cover",
    "image",
    "comparison",
    "steps",
    "diagram",
    "data",
    "cards",
    "quote",
    "conclusion",
]


class PresentationOptions(BaseModel):
    design: bool = Field(default=False, strict=True)
    style: Theme = "auto"
    pictures: bool = Field(default=False, strict=True)
    keywords: str = Field(default="", max_length=70)


class Slide(BaseModel):
    layout: Layout = "auto"
    image_query: str = Field(default="", max_length=100)
    show_photo: bool = True
    custom: bool = True
    heading: str = Field(min_length=2, max_length=68)
    points: list[Point] = Field(min_length=1, max_length=3)
    notes: str = Field(min_length=30, max_length=1300)
    ref: int = Field(ge=0)


class Result(BaseModel):
    theme: Theme = "auto"
    items: list[Slide] = Field(min_length=MIN, max_length=MAX)


def check(req, out):
    if len(out.items) != req.count:
        raise ValueError("Проверьте количество слайдов.")
    if len({s.heading.strip().casefold() for s in out.items}) != req.count:
        raise ValueError("У слайдов должны быть разные заголовки.")
    if any(len(s.notes.strip()) < 30 or len(s.heading.strip()) < 2 for s in out.items):
        raise ValueError("Заполните заголовки и речь.")


def compact(text, maximum):
    if len(text) <= maximum:
        return text
    short = text[: maximum - 1].rsplit(" ", 1)[0].strip(" .,")
    return short + "…"


def offline(req, facts):
    if len(facts) < req.count - 2:
        raise ValueError(
            f"Для {req.count} слайдов нужно не менее {req.count - 2} предложений или выберите генерацию ИИ."
        )
    first = facts[0]
    intro = Slide(
        heading=compact(req.title, 68),
        points=[req.audience, "Обсуждение и самостоятельная проверка"],
        notes=f"Сегодня разберём тему «{req.title}». Начнём с исходного материала. {first['text']} Обсудим, почему это важно для нашей задачи.",
        ref=first["ref"],
    )
    items = [intro]
    prompts = [
        "Как это можно проверить?",
        "Что изменится при других условиях?",
        "Какие сведения стоит сопоставить?",
        "Как применить это на практике?",
    ]
    for i in range(req.count - 2):
        chunk = facts[len(facts) * i // (req.count - 2) : len(facts) * (i + 1) // (req.count - 2)][
            :3
        ]
        key = chunk[0]
        heading = f"{i + 1}. " + compact(key["text"].rstrip("."), 60)
        points = [compact(f["text"], 105) for f in chunk[1:]]
        points.append(prompts[i % 4])
        speech = (
            " ".join(q["text"] for q in chunk)
            + " "
            + prompts[i % 4]
            + " Сначала предложите своё объяснение, затем сверьте его с материалом."
        )
        items.append(Slide(heading=heading, points=points, notes=speech, ref=key["ref"]))
    items.append(
        Slide(
            heading="Обсуждение и выводы",
            points=[
                "Назовите главный вывод",
                "Подтвердите его фрагментом материала",
                "Укажите одно ограничение",
            ],
            notes=f"Вернёмся к теме «{req.title}». {facts[-1]['text']} Какой вывод можно сделать с учётом этого условия? Приведите его обоснование.",
            ref=facts[-1]["ref"],
        )
    )
    for i, slide in enumerate(items):
        slide.layout = (
            "cover"
            if not i
            else "conclusion"
            if i == len(items) - 1
            else ("cards", "image", "steps", "diagram", "comparison")[(i - 1) % 5]
        )
    return Result(items=items, theme=req.style if req.style != "auto" else "studio")


# Paper, ink, accent, second accent, tinted surface, cover, cover accent, display face.
PALETTES = {
    "studio": ("F1F5FD", "112340", "234FCB", "006F69", "DCE6FA", "112340", "8CF2CD", "Arial"),
    "journal": ("FEFAF1", "342820", "9C3623", "5F4637", "F7E5D6", "F6EADB", "95362C", "Georgia"),
    "night": ("101624", "F1F6FF", "94DDFF", "D4B5FF", "232F43", "0C1322", "B6F9A3", "Arial"),
    "nature": ("F4F7EF", "143F35", "12644C", "754516", "DFEDDE", "123E32", "DCFC91", "Georgia"),
    "amber": ("FFF8EC", "2F221F", "A8430D", "764A01", "F9E8CF", "FFCB5B", "753700", "Arial"),
    "plum": ("FCF7FD", "341E4A", "7037AE", "8E2863", "F0E3FC", "402366", "FFD7A1", "Georgia"),
}
NAMES = {
    "cover": "Тема занятия",
    "image": "Иллюстрация",
    "steps": "Порядок действий",
    "diagram": "Связи",
    "comparison": "Сопоставление",
    "data": "Разбор данных",
    "quote": "Ключевой вопрос",
    "cards": "Опорные тезисы",
    "conclusion": "Обсуждение",
}
W = 13.333
WHITE = "FFFFFF"


def shape(s, x, y, w, h, color, form=MSO_SHAPE.RECTANGLE):
    item = s.shapes.add_shape(form, Inches(x), Inches(y), Inches(w), Inches(h))
    item.fill.solid()
    item.fill.fore_color.rgb = RGBColor.from_string(color)
    item.line.fill.background()
    item.shadow.inherit = False
    return item


def font_size(text, width, height, size, bold):
    # Conservative wrapping estimate for narrow cards and long headings.
    for pt in range(size, 10, -1):
        cap = width * 72 / pt
        lines = 1
        line = 0
        for word in text.split():
            units = sum(
                0.31
                if c in " .,:;!|il"
                else 0.85
                if c in "ЖЩШЮЫМФW@жшщюмф"
                else 0.63
                if c.isupper()
                else 0.55
                for c in word
            )
            units *= 1.08 if bold else 1.02
            if line and line + units > cap:
                lines += 1
                line = 0
            lines += int(units // cap)
            line += (units % cap) + 0.28
        if lines * pt * 1.34 <= height * 72:
            return pt
    return 11


def box(s, x, y, w, h, text, size, color, bold=False, font="Arial", href=""):
    t = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    a = t.text_frame
    a.clear()
    a.word_wrap = True
    a.auto_size = None
    a.margin_left = a.margin_right = a.margin_top = a.margin_bottom = 0
    a.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = a.paragraphs[0]
    p.text = text
    p.space_before = p.space_after = Pt(0)
    p.line_spacing = 1.03
    p.font.name = font
    p.font.size = Pt(font_size(text, w, h, size, bold))
    p.font.bold = bold
    p.font.color.rgb = RGBColor.from_string(color)
    if href:
        t.click_action.hyperlink.address = href
    return t


def photograph(s, photo, x, y, w, h):
    pic = s.shapes.add_picture(
        image_file(photo), Inches(x), Inches(y), width=Inches(w), height=Inches(h)
    )
    a, b = pic.image.size
    ratio = (a / b) / (w / h)
    if ratio > 1:
        pic.crop_left = pic.crop_right = (1 - 1 / ratio) / 2
    else:
        pic.crop_top = pic.crop_bottom = (1 - ratio) / 2
    pic.click_action.hyperlink.address = photo["url"]
    pic.name = photo["title"] + " · " + photo["creator"] + " · " + photo["license"]


def citations(photo):
    return f"Фото «{photo['title']}» · {photo['creator']} · {photo['license']}. Кадрирование по макету.\n{photo['url']}\n{photo['license_url']}"


def draw(s, slide, idx, total, theme, photo):
    paper, ink, primary, second, tint, cover, highlight, font = PALETTES[theme]
    mode = slide.layout
    if mode == "auto":
        mode = (
            "cover"
            if not idx
            else "conclusion"
            if idx == total - 1
            else ("steps", "cards", "comparison", "diagram")[idx % 4]
        )
    special = mode in {"cover", "conclusion", "quote"}
    bg = cover if special else paper
    main = (ink if theme in {"amber", "journal"} else WHITE) if special else ink
    accent = highlight if special else primary
    fill = s.background.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor.from_string(bg)
    heading = slide.heading
    no = f"{idx + 1:02}   /   {total:02}"
    x = 0.64
    photo_left = bool(
        photo and ((theme in ("journal", "plum") and special) or (not special and idx % 2))
    )
    if photo and photo_left:
        x = 6.32
    right = 12.69 if (not photo or photo_left) else 7.05
    span = right - x
    if theme == "journal":
        shape(s, x, 0.32, span, 0.032, accent)
    elif theme in ("nature", "plum"):
        shape(s, x, 0.43, 0.20, 0.20, accent, MSO_SHAPE.OVAL)
    else:
        shape(s, x, 0.43, 0.38, 0.16, accent)
    offset = 0 if theme == "journal" else 0.51
    box(s, x + offset, 0.36, span - 1.6, 0.35, NAMES[mode].upper(), 12, accent, True)
    box(s, right - 1.03, 0.36, 1.15, 0.35, no, 12, accent, True)
    tag = (
        f"Источник [{slide.ref}]  /  Фрагмент приведён в тексте выступления"
        if slide.ref
        else "Материал для проверки преподавателем"
    )
    if photo:
        inset = 0.33 if theme in ("journal", "nature") else 0
        px = 0 if photo_left else 7.65
        photograph(s, photo, px + inset, inset, 5.683 - inset * 2, 7.5 - 2 * inset)
        if theme in ("studio", "night", "amber"):
            shape(s, 5.60 if photo_left else 7.65, 0, 0.08, 7.5, accent)
        box(
            s,
            x,
            0.95,
            span,
            1.87 if special else 1.5,
            heading,
            37 if special else 31,
            main,
            True,
            font,
        )
        top = 3.0 if special else 2.67
        step = (6.18 - top) / len(slide.points)
        for k, t in enumerate(slide.points):
            y = top + k * step
            shape(s, x, y, 0.048, step - 0.12, accent)
            box(s, x + 0.23, y, span - 0.26, step - 0.12, t, 19, main)
        box(s, x, 6.35, span, 0.34, tag, 10, accent)
        box(
            s,
            x,
            6.76,
            span,
            0.32,
            "Фото · " + compact(photo["creator"], 36) + " · " + photo["license"],
            11,
            accent,
            True,
            href=photo["url"],
        )
        return
    box(s, x, 6.83, span, 0.27, tag, 11, accent)
    if special:
        if theme in ("journal", "plum"):
            shape(s, x, 0.99, 0.045, 5.14, accent)
            x += 0.28
            span -= 0.30
        box(s, x, 0.98, span, 2.1, heading, 45, main, True, font)
        for k, t in enumerate(slide.points):
            y = 3.29 + k * 1.04
            box(s, x, y, 0.68, 0.85, f"{k + 1:02}", 17, accent, True)
            box(s, x + 0.82, y, span - 0.85, 0.85, t, 22, main)
        return
    box(s, x, 0.86, span, 1.48, heading, 34, ink, True, font)
    numbers = [re.search(r"(?<![\d.,])(\d{1,3}(?:[.,]\d+)?)\s*%", p) for p in slide.points]
    if (
        mode == "data"
        and sum(map(bool, numbers)) >= 2
        and all(0 <= float(n[1].replace(",", ".")) <= 100 for n in numbers if n)
    ):
        for k, (m, text) in enumerate(zip(numbers, slide.points)):
            y = 2.65 + 1.30 * k
            if not m:
                box(s, 0.63, y, 11.9, 1, text, 21, ink, True)
                continue
            color = primary if k % 2 == 0 else second
            label = (text[: m.start()] + " " + text[m.end() :]).strip(" —–−-:,.")
            box(s, 0.63, y, 2.0, 0.95, m[1] + " %", 30, color, True, font)
            box(s, 2.85, y - 0.07, 9.7, 0.65, label, 18, ink)
            shape(s, 2.85, y + 0.67, 9.69, 0.18, tint)
            value = float(m[1].replace(",", "."))
            if value:
                shape(s, 2.85, y + 0.67, 9.69 * value / 100, 0.18, color)
        return
    if mode in ("steps", "image", "data") or max(map(len, slide.points)) > 80:
        for k, t in enumerate(slide.points):
            y = 2.52 + 1.33 * k
            if mode == "steps" and k < len(slide.points) - 1:
                shape(s, 0.97, y + 0.5, 0.035, 1.39, primary)
            shape(s, x, y + 0.10, 0.73, 0.73, tint, MSO_SHAPE.OVAL)
            box(s, x + 0.24, y + 0.10, 0.48, 0.73, str(k + 1), 17, primary, True)
            box(s, 1.75, y, 10.87, 1.0, t, 22, main)
        return
    count = len(slide.points)
    step = (span + 0.18) / count
    for k, t in enumerate(slide.points):
        px = x + k * step
        width = step - 0.18
        if mode == "comparison":
            shape(s, px, 2.66, width, 0.066, primary if k % 2 == 0 else second)
            box(
                s,
                px,
                2.95,
                width - 0.1,
                0.84,
                f"{k + 1:02}",
                30,
                primary if k % 2 == 0 else second,
                True,
                font,
            )
            box(s, px, 3.8, width - 0.2, 2.22, t, 24, ink)
        elif mode == "diagram":
            top = 2.65 + 0.37 * k
            shape(s, px, top, width - 0.2, 2.8, tint)
            box(s, px + 0.24, top + 0.13, width - 0.7, 0.45, f"0{k + 1}", 16, primary, True)
            box(s, px + 0.24, top + 0.65, width - 0.68, 1.94, t, 19, ink)
            if k < count - 1:
                shape(s, px + width - 0.17, top + 1.27, 0.31, 0.4, primary, MSO_SHAPE.CHEVRON)
        else:
            colored = theme not in ("night", "journal") and k != 2
            color = (primary if k == 0 else second) if colored else tint
            fg = WHITE if colored else ink
            shape(s, px, 2.73, width, 3.65, color)
            box(s, px + 0.23, 2.98, width - 0.46, 0.55, f"0{k + 1}", 17, fg, True)
            box(s, px + 0.23, 3.55, width - 0.46, 2.52, t, 23, fg, False, font)


def export(req, out, refs, art=None, designs=None):
    import creative

    deck = Presentation()
    deck.slide_width = Inches(W)
    deck.slide_height = Inches(7.5)
    deck.core_properties.author = ""
    deck.core_properties.title = req.title
    doc = document(
        req.title,
        "Текст выступления",
        f"{req.audience}  ·  Слайдов {req.count}  ·  План {req.minutes} мин",
    )
    theme = out.theme if out.theme != "auto" else "studio"
    photos = []
    for idx, slide in enumerate(out.items):
        number = idx + 1
        photo = (art or {}).get(str(idx)) if slide.show_photo else None
        s = deck.slides.add_slide(deck.slide_layouts[6])
        page = (designs or {}).get(str(idx))
        if page and slide.custom and bool(photo) == any(e[0] == "photo" for e in page["elements"]):
            creative.render(s, page, slide, photo)
        else:
            draw(s, slide, idx, req.count, theme, photo)
        credit = citations(photo) if photo else ""
        if credit:
            photos.append((number, credit))
        s.notes_slide.notes_text_frame.text = slide.notes + ("\n\n" + credit if credit else "")
        doc.add_heading(f"{number:02}. {slide.heading}", level=1)
        doc.add_paragraph(slide.notes)
        if slide.ref:
            doc.add_paragraph(f"Источник [{slide.ref}]")
    appendix(doc, refs)
    if photos:
        doc.add_heading("Иллюстрации и лицензии", 1)
        for n, text in photos:
            doc.add_heading(f"Слайд {n}", 2)
            doc.add_paragraph(text)
    return {"slides.pptx": save(deck), "speech.docx": save(doc)}
