"""Тесты печатного прайса iPhone (строки + PDF)."""
from app.utils.iphone_print_price import (
    build_print_catalog,
    dedupe_tradein_lines,
    extract_color_name_en,
    format_new_iphone_line,
    format_tradein_line,
    group_lines_with_blanks,
    print_model_display,
    split_new_into_columns,
)
from app.utils.iphone_print_pdf import build_iphone_price_pdf_bytes, pdf_page_count


def test_extract_color_space_black():
    assert extract_color_name_en("Apple iPhone Air 256Gb Space Black eSim") == "Space Black"


def test_extract_color_soft_pink():
    assert extract_color_name_en("iPhone 17e 256Gb Soft Pink eSim") == "Soft Pink"


def test_extract_color_yellow():
    assert extract_color_name_en("Apple iPhone 14 Yellow 128Gb Новый") == "Yellow"


def test_format_new_line_no_emoji():
    p = {
        "name": "Apple iPhone 14 Yellow 128Gb Новый (без RuStore)",
        "price": "42900₽",
    }
    line = format_new_iphone_line(p)
    assert line is not None
    assert "🟡" not in line.text
    assert "Yellow" in line.text
    assert "Sim+eSim" in line.text
    assert line.text.endswith("42900")
    assert line.text.startswith("14 128")


def test_format_new_line_esim():
    p = {
        "name": "Apple iPhone 17 Pro 256Gb Silver eSim Новый (без RuStore)",
        "price": "91500₽",
    }
    line = format_new_iphone_line(p)
    assert line is not None
    assert "17 PRO 256 Silver eSim - 91500" == line.text


def test_stock_marker_when_available():
    p = {
        "name": "Apple iPhone 17 Pro 256Gb Silver eSim Новый (без RuStore)",
        "price": "91500₽",
        "availability_status": "available",
    }
    line = format_new_iphone_line(p)
    assert line is not None
    assert line.in_stock is True
    assert line.text.endswith("91500•")
    assert "•" == line.text[-1]


def test_no_stock_marker_on_order():
    p = {
        "name": "Apple iPhone 17 Pro 256Gb Silver eSim Новый (без RuStore)",
        "price": "91500₽",
        "availability_status": "on_order",
    }
    line = format_new_iphone_line(p)
    assert line is not None
    assert line.in_stock is False
    assert "•" not in line.text
    assert line.text.endswith("91500")


def test_color_alias_air_and_pro():
    air = format_new_iphone_line(
        {"name": "Apple iPhone Air 256Gb Black eSim Новый", "price": "74900₽"}
    )
    assert air is not None
    assert "Space Black" in air.text

    pro = format_new_iphone_line(
        {"name": "Apple iPhone 17 Pro 256Gb Blue eSim Новый", "price": "90100₽"}
    )
    assert pro is not None
    assert "Deep Blue" in pro.text

    base = format_new_iphone_line(
        {"name": "Apple iPhone 17 256Gb Blue eSim Новый", "price": "70500₽"}
    )
    assert base is not None
    assert "Mist Blue" in base.text


def test_group_blank_between_esim_and_sim():
    from app.utils.iphone_print_price import PrintPriceLine

    lines = [
        PrintPriceLine("17 256 Black eSim - 1", "17", "256", 1, storage="eSim"),
        PrintPriceLine("17 256 White eSim - 2", "17", "256", 2, storage="eSim"),
        PrintPriceLine("17 256 Black Sim+eSim - 3", "17", "256", 3, storage="Sim+eSim"),
        PrintPriceLine("17 256 White Sim+eSim - 4", "17", "256", 4, storage="Sim+eSim"),
    ]
    grouped = group_lines_with_blanks(lines)
    texts = [L.text if not L.is_blank else "<blank>" for L in grouped]
    assert texts == [
        "17 256 Black eSim - 1",
        "17 256 White eSim - 2",
        "<blank>",
        "17 256 Black Sim+eSim - 3",
        "17 256 White Sim+eSim - 4",
    ]


def test_format_tradein_no_code_no_color():
    p = {
        "name": "iPhone 13 Pro 128Gb Green 2614",
        "price": "37900₽",
    }
    line = format_tradein_line(p)
    assert line is not None
    assert "2614" not in line.text
    assert "🟢" not in line.text
    assert "Green" not in line.text
    assert "13 PRO 128" in line.text
    assert "37900" in line.text


def test_dedupe_tradein():
    from app.utils.iphone_print_price import PrintPriceLine

    a = PrintPriceLine("13 PRO 128 Sim+eSim - 37900", "13 Pro", "128", 37900)
    b = PrintPriceLine("13 PRO 128 Sim+eSim - 37900", "13 Pro", "128", 37900)
    c = PrintPriceLine("14 PRO 128 eSim - 43500", "14 Pro", "128", 43500)
    out = dedupe_tradein_lines([a, b, c])
    assert len(out) == 2


def test_print_model_display_pro_max():
    assert print_model_display("17 Pro Max") == "17 PRO MAX"
    assert print_model_display("16E") == "16e"
    assert print_model_display("Air") == "Air"


def test_color_alias_18_pro():
    line = format_new_iphone_line(
        {
            "name": "Apple iPhone 18 Pro 256Gb White eSim Новый",
            "price": "128500₽",
        }
    )
    assert line is not None
    assert line.sort_model == "18 Pro"
    assert "Silver" in line.text
    assert "eSim" in line.text

    glacier = format_new_iphone_line(
        {
            "name": "Apple iPhone 18 Pro Max 512Gb Blue Sim+eSim Новый",
            "price": "175000₽",
        }
    )
    assert glacier is not None
    assert glacier.sort_model == "18 Pro Max"
    assert "Glacier" in glacier.text
    assert "Sim+eSim" in glacier.text

    burgundy = format_new_iphone_line(
        {
            "name": "Apple iPhone 18 Pro 256Gb 🔴 eSim Новый",
            "price": "134500₽",
        }
    )
    assert burgundy is not None
    assert "Burgundy" in burgundy.text


def test_18_pro_goes_to_right_column():
    from app.utils.iphone_print_price import PrintPriceLine

    lines = [
        PrintPriceLine("14 128 Yellow Sim+eSim - 1", "14", "128", 1),
        PrintPriceLine("Air 256 Black eSim - 2", "Air", "256", 2),
        PrintPriceLine("17 PRO 256 Silver eSim - 3", "17 Pro", "256", 3),
        PrintPriceLine("17 PRO MAX 256 Silver eSim - 4", "17 Pro Max", "256", 4),
        PrintPriceLine("18 PRO 256 Silver eSim - 5", "18 Pro", "256", 5),
        PrintPriceLine("18 PRO MAX 256 Burgundy eSim - 6", "18 Pro Max", "256", 6),
    ]
    grouped = group_lines_with_blanks(lines)
    left, right = split_new_into_columns(grouped)
    left_models = {L.sort_model for L in left if not L.is_blank}
    right_models = {L.sort_model for L in right if not L.is_blank}
    assert "14" in left_models
    assert "Air" in left_models
    assert "17 Pro" in right_models
    assert "17 Pro Max" in right_models
    assert "18 Pro" in right_models
    assert "18 Pro Max" in right_models


def test_build_pdf_smoke_one_page():
    news = [
        {
            "name": "Apple iPhone 14 Yellow 128Gb Новый (без RuStore)",
            "price": "42900₽",
        },
        {
            "name": "Apple iPhone 17 256Gb Black eSim Новый (без RuStore)",
            "price": "71500₽",
        },
        {
            "name": "Apple iPhone 17 Pro 256Gb Silver eSim Новый (без RuStore)",
            "price": "91500₽",
        },
        {
            "name": "Apple iPhone 17 Pro Max 512Gb Silver Новый (без RuStore)",
            "price": "127900₽",
        },
    ]
    trades = [
        {"name": "iPhone 13 Pro 128Gb Green 2614", "price": "37900₽"},
        {"name": "iPhone 13 Pro 128Gb White 4181", "price": "37900₽"},
        {"name": "iPhone 14 Pro 128Gb White 7937", "price": "43500₽"},
        {"name": "iPhone 16 Pro Max 256Gb Natural Titanium 6935", "price": "79900₽"},
    ]
    left, right, tradein = build_print_catalog(news, trades)
    assert left
    assert right
    assert len(tradein) == 3  # два 13 Pro дедупятся

    pdf = build_iphone_price_pdf_bytes(news, trades)
    assert pdf[:4] == b"%PDF"
    assert pdf_page_count(pdf) == 1


# ---------------------------------------------------------------------------
# Новая блочная структура и тесты вмещения на лист A4
# ---------------------------------------------------------------------------

import io
from datetime import datetime, timezone

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas as rl_canvas

from app.utils.iphone_print_pdf import (
    _ensure_fonts,
    _render_plan_to_canvas,
    compute_pdf_layout,
    format_price_date_label,
)
from app.utils.iphone_print_price import (
    build_print_blocks,
    format_memory_label,
    format_price_rub,
    memory_sort_key,
)
from app.utils.iphone_print_price_config import (
    COLUMN_GAP_MM,
    MAX_BODY_FONT_SIZE,
    MIN_BODY_FONT_SIZE,
    PAGE_MARGIN_BOTTOM_MM,
    PAGE_MARGIN_MM,
    PAGE_MARGIN_TOP_MM,
    TRADEIN_SECTION_TITLE,
)


class _TrackingCanvas(rl_canvas.Canvas):
    """Canvas-обёртка, записывающая геометрию всех текстовых/графических команд."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._cur_font = "Helvetica"
        self._cur_size = 10.0
        self.page_num = 1
        # (page, x0, x1, y, text, align)
        self.texts: list[tuple[int, float, float, float, str, str]] = []
        # (page, x0, y0, x1, y1)
        self.rects: list[tuple[int, float, float, float, float]] = []
        # (page, cx, cy, r)
        self.circles: list[tuple[int, float, float, float]] = []

    def setFont(self, psfontname, size, leading=None):
        self._cur_font = psfontname
        self._cur_size = float(size)
        return super().setFont(psfontname, size, leading)

    def drawString(self, x, y, text, mode=None, charSpace=0, direction=None, wordSpace=None):
        w = pdfmetrics.stringWidth(str(text), self._cur_font, self._cur_size)
        self.texts.append((self.page_num, float(x), float(x) + w, float(y), str(text), "left"))
        return super().drawString(x, y, text, mode=mode, charSpace=charSpace, direction=direction, wordSpace=wordSpace)

    def drawRightString(self, x, y, text, mode=None, charSpace=0, direction=None, wordSpace=None):
        w = pdfmetrics.stringWidth(str(text), self._cur_font, self._cur_size)
        self.texts.append((self.page_num, float(x) - w, float(x), float(y), str(text), "right"))
        return super().drawRightString(x, y, text, mode=mode, charSpace=charSpace, direction=direction, wordSpace=wordSpace)

    def rect(self, x, y, width, height, stroke=1, fill=0):
        self.rects.append((self.page_num, float(x), float(y), float(x) + float(width), float(y) + float(height)))
        return super().rect(x, y, width, height, stroke=stroke, fill=fill)

    def roundRect(self, x, y, width, height, radius, stroke=1, fill=0):
        self.rects.append((self.page_num, float(x), float(y), float(x) + float(width), float(y) + float(height)))
        return super().roundRect(x, y, width, height, radius, stroke=stroke, fill=fill)

    def circle(self, x_cen, y_cen, r, stroke=1, fill=0):
        self.circles.append((self.page_num, float(x_cen), float(y_cen), float(r)))
        return super().circle(x_cen, y_cen, r, stroke=stroke, fill=fill)

    def showPage(self):
        self.page_num += 1
        return super().showPage()


def _render_and_validate_geometry(
    news: list[dict],
    trades: list[dict],
    *,
    generated_at: datetime | None = None,
) -> tuple[bytes, object, _TrackingCanvas]:
    """Рендерит PDF через TrackingCanvas и строго валидирует все границы A4 и отсутствие наложений."""
    _ensure_fonts()
    blocks, tradein_rows = build_print_blocks(news, trades)
    plan = compute_pdf_layout(blocks, tradein_rows)
    date_label = format_price_date_label(generated_at)

    buf = io.BytesIO()
    tc = _TrackingCanvas(buf, pagesize=A4)
    _render_plan_to_canvas(tc, plan, date_label=date_label)
    tc.save()
    pdf_bytes = buf.getvalue()

    page_w, page_h = A4
    margin_x = PAGE_MARGIN_MM * mm
    margin_top = PAGE_MARGIN_TOP_MM * mm
    margin_bottom = PAGE_MARGIN_BOTTOM_MM * mm
    gap = COLUMN_GAP_MM * mm
    col_w = (page_w - 2.0 * margin_x - gap) / 2.0
    left_max_x = margin_x + col_w + 0.5
    right_min_x = margin_x + col_w + gap - 0.5
    tol = 0.8

    # 1. Все прямоугольники в пределах полей A4
    for p, x0, y0, x1, y1 in tc.rects:
        assert x0 >= margin_x - tol, f"rect x0={x0} < margin_x={margin_x} (page {p})"
        assert x1 <= page_w - margin_x + tol, f"rect x1={x1} > right={page_w - margin_x} (page {p})"
        assert y0 >= margin_bottom - tol, f"rect y0={y0} < bottom={margin_bottom} (page {p})"
        assert y1 <= page_h - margin_top + tol, f"rect y1={y1} > top={page_h - margin_top} (page {p})"

    # 2. Все тексты в пределах полей A4
    for p, x0, x1, y, txt, _ in tc.texts:
        assert x0 >= margin_x - tol, f"text '{txt}' x0={x0} < margin_x (page {p})"
        assert x1 <= page_w - margin_x + tol, f"text '{txt}' x1={x1} > right (page {p})"
        assert y >= margin_bottom - tol, f"text '{txt}' y={y} < bottom (page {p})"
        assert y <= page_h - margin_top + tol, f"text '{txt}' y={y} > top (page {p})"

    # 3. В контентной области (ниже шапки и выше футера) тексты на одной строке не перекрываются
    header_bottom = page_h - margin_top - 36.0
    footer_top = margin_bottom + 14.0
    by_page_row: dict[tuple[int, int], list[tuple[float, float, str]]] = {}
    for p, x0, x1, y, txt, _ in tc.texts:
        if footer_top < y < header_bottom:
            # Текст не должен пересекать межколоночный зазор
            in_left = x1 <= left_max_x
            in_right = x0 >= right_min_x
            assert in_left or in_right, f"text '{txt}' crosses column gap: [{x0:.1f}, {x1:.1f}]"
            row_bucket = round(y / 2.5)
            by_page_row.setdefault((p, row_bucket), []).append((x0, x1, txt))

    for (p, _), spans in by_page_row.items():
        spans.sort(key=lambda s: s[0])
        for (ax0, ax1, atxt), (bx0, bx1, btxt) in zip(spans, spans[1:]):
            assert ax1 <= bx0 + 0.3, (
                f"overlap on page {p}: '{atxt}' [{ax0:.1f}..{ax1:.1f}] "
                f"vs '{btxt}' [{bx0:.1f}..{bx1:.1f}]"
            )

    # 4. Кружки наличия не перекрывают текст
    for p, cx, cy, r in tc.circles:
        assert cx - r >= margin_x - tol
        assert cx + r <= page_w - margin_x + tol
        assert cy - r >= margin_bottom - tol
        assert cy + r <= page_h - margin_top + tol

    assert pdf_bytes[:4] == b"%PDF"
    assert pdf_page_count(pdf_bytes) == len(plan.pages)
    return pdf_bytes, plan, tc


def _make_item(
    model: str,
    mem: str,
    color: str,
    storage: str,
    price: int,
    *,
    in_stock: bool = False,
) -> dict:
    st_tag = "eSim" if storage == "eSim" else ("2sim" if storage == "2sim" else "1+1")
    mem_tag = mem if mem.upper().endswith("TB") else f"{mem}Gb"
    return {
        "name": f"Apple iPhone {model} {mem_tag} {color} {st_tag} Новый",
        "price": f"{price}₽",
        "availability_status": "available" if in_stock else "on_order",
    }


def _build_realistic_live_catalog() -> list[dict]:
    """~85 позиций, повторяющих реальную структуру живого каталога (14..18 Pro Max + 2sim)."""
    items: list[dict] = []
    # 14 (5)
    for col, pr in [("Blue", 46500), ("Starlight", 47900), ("Yellow", 47900), ("Midnight", 54900)]:
        items.append(_make_item("14", "128", col, "Sim+eSim", pr))
    items.append(_make_item("14", "512", "Midnight", "Sim+eSim", 49500))
    # 15 (3)
    for col, pr in [("Blue", 58500), ("Black", 58900), ("Pink", 59900)]:
        items.append(_make_item("15", "128", col, "Sim+eSim", pr))
    # 16 (5)
    for col, pr in [("White", 65500), ("Black", 65900), ("Pink", 66900), ("Teal", 66900), ("Ultramarine", 66900)]:
        items.append(_make_item("16", "128", col, "Sim+eSim", pr))
    # 17e (6)
    for col, pr in [("Soft Pink", 59900), ("White", 59900), ("Black", 62900)]:
        items.append(_make_item("17e", "256", col, "eSim", pr))
    for col, pr, st in [("White", 65500, True), ("Black", 67900, False), ("Soft Pink", 67900, False)]:
        items.append(_make_item("17e", "256", col, "Sim+eSim", pr, in_stock=st))
    # 17 (5)
    for col in ("Black", "Lavender", "Mist Blue", "Sage", "White"):
        items.append(_make_item("17", "256", col, "Sim+eSim", 76500, in_stock=True))
    # Air (4)
    for col, pr, st in [("Sky Blue", 75500, False), ("Space Black", 76500, False), ("Gold", 77500, True), ("Cloud White", 79900, False)]:
        items.append(_make_item("Air", "256", col, "eSim", pr, in_stock=st))
    # 17 Pro (12)
    for mem, base in [("256", 95500), ("512", 112500)]:
        for idx, col in enumerate(("Cosmic Orange", "Deep Blue", "Silver")):
            items.append(_make_item("17 Pro", mem, col, "eSim", base + idx * 4000, in_stock=(mem == "256" and idx == 0)))
            items.append(_make_item("17 Pro", mem, col, "Sim+eSim", base + 5000 + idx * 4000))
    # 17 Pro Max (13, включая 2sim)
    for mem, base in [("256", 98500), ("512", 114900)]:
        for idx, col in enumerate(("Cosmic Orange", "Deep Blue", "Silver")):
            items.append(_make_item("17 Pro Max", mem, col, "eSim", base + idx * 4000, in_stock=(mem == "256" and idx == 1)))
            items.append(_make_item("17 Pro Max", mem, col, "Sim+eSim", base + 7000 + idx * 4000))
    items.append(_make_item("17 Pro Max", "256", "Deep Blue", "2sim", 115900))
    # 18 Pro (16)
    for mem, base in [("256", 111900), ("512", 130500)]:
        for idx, col in enumerate(("Black", "Burgundy", "Glacier", "Silver")):
            items.append(_make_item("18 Pro", mem, col, "eSim", base + idx * 1500, in_stock=(idx < 3)))
            items.append(_make_item("18 Pro", mem, col, "Sim+eSim", base + 9000 + idx * 1500, in_stock=(mem == "256" and idx < 2)))
    # 18 Pro Max (16)
    for mem, base in [("256", 120500), ("512", 138500)]:
        for idx, col in enumerate(("Black", "Burgundy", "Glacier", "Silver")):
            items.append(_make_item("18 Pro Max", mem, col, "eSim", base + idx * 1000, in_stock=(idx < 3)))
            items.append(_make_item("18 Pro Max", mem, col, "Sim+eSim", base + 10000 + idx * 1000, in_stock=(mem == "256" and idx < 3)))
    return items


def _build_tradein_sample(count: int = 6) -> list[dict]:
    pool = [
        {"name": "iPhone 13 Pro 128Gb Green 2614", "price": "37900₽", "availability_status": "available"},
        {"name": "iPhone 13 Pro 256Gb Gold 2614", "price": "41900₽", "availability_status": "on_order"},
        {"name": "iPhone 14 Pro 128Gb White 7937", "price": "43500₽", "availability_status": "available"},
        {"name": "iPhone 14 Pro Max 256Gb Black 7937", "price": "53900₽", "availability_status": "on_order"},
        {"name": "iPhone 15 Pro 128Gb Natural Titanium 4181", "price": "61500₽", "availability_status": "available"},
        {"name": "iPhone 15 Pro Max 256Gb Blue Titanium 4181", "price": "71500₽", "availability_status": "on_order"},
        {"name": "iPhone 16 Pro 256Gb Desert Titanium 6935", "price": "75900₽", "availability_status": "available"},
        {"name": "iPhone 16 Pro Max 256Gb Natural Titanium 6935", "price": "79900₽", "availability_status": "on_order"},
        {"name": "iPhone 16 Pro Max 512Gb Black Titanium 6935", "price": "91900₽", "availability_status": "available"},
        {"name": "iPhone 17 Pro 256Gb Silver 6935", "price": "88900₽", "availability_status": "available"},
    ]
    return pool[:count]


def test_memory_sort_numeric_order():
    mems = ["512", "1TB", "128", "2TB", "256", "64"]
    assert sorted(mems, key=memory_sort_key) == ["64", "128", "256", "512", "1TB", "2TB"]


def test_format_price_and_memory_labels():
    assert format_price_rub(46500) == "46 500"
    assert format_price_rub(129900) == "129 900"
    assert format_price_rub(1050000) == "1 050 000"
    assert format_memory_label("128") == "128 ГБ"
    assert format_memory_label("1TB") == "1 ТБ"
    assert format_memory_label("2TB") == "2 ТБ"


def test_build_print_blocks_merges_esim_and_sim_matrix():
    news = [
        _make_item("18 Pro", "256", "Black", "eSim", 113500, in_stock=True),
        _make_item("18 Pro", "256", "Black", "Sim+eSim", 123500, in_stock=False),
        _make_item("18 Pro", "256", "Silver", "eSim", 113500, in_stock=True),
        _make_item("18 Pro", "256", "Silver", "Sim+eSim", 124900, in_stock=True),
    ]
    blocks, tradeins = build_print_blocks(news, [])
    assert len(blocks) == 1
    assert not tradeins
    grp = blocks[0].groups[0]
    assert blocks[0].title == "iPhone 18 Pro"
    assert grp.memory_label == "256 ГБ"
    assert grp.storage_columns == ("eSim", "Sim+eSim")
    assert len(grp.rows) == 2
    black_row = [r for r in grp.rows if r.color == "Black"][0]
    assert black_row.cells[0].price_rub == 113500 and black_row.cells[0].in_stock is True
    assert black_row.cells[1].price_rub == 123500 and black_row.cells[1].in_stock is False


def test_build_print_blocks_handles_2sim_alongside_esim_and_sim():
    news = [
        _make_item("17 Pro Max", "256", "Deep Blue", "eSim", 102500, in_stock=True),
        _make_item("17 Pro Max", "256", "Deep Blue", "Sim+eSim", 108900, in_stock=False),
        _make_item("17 Pro Max", "256", "Deep Blue", "2sim", 115900, in_stock=False),
    ]
    blocks, _ = build_print_blocks(news, [])
    grp = blocks[0].groups[0]
    assert grp.storage_columns == ("eSim", "Sim+eSim")
    assert len(grp.rows) == 2
    assert grp.rows[0].label == "Deep Blue"
    assert grp.rows[1].label == "Deep Blue (2sim)"
    assert grp.rows[1].cells == (None, grp.rows[1].cells[1])
    assert grp.rows[1].cells[1].price_rub == 115900


def test_build_print_blocks_dedupes_same_color_storage():
    news = [
        _make_item("16", "128", "Black", "Sim+eSim", 67900, in_stock=False),
        _make_item("16", "128", "Black", "Sim+eSim", 65900, in_stock=False),
        _make_item("16", "128", "Black", "Sim+eSim", 65900, in_stock=True),
    ]
    blocks, _ = build_print_blocks(news, [])
    grp = blocks[0].groups[0]
    assert grp.storage_columns == ("Sim+eSim",)
    assert len(grp.rows) == 1
    assert grp.rows[0].cells[0].price_rub == 65900
    assert grp.rows[0].cells[0].in_stock is True


def test_a4_fit_empty_catalog():
    pdf, plan, tc = _render_and_validate_geometry([], [])
    assert plan.fits_single_page is True
    assert pdf_page_count(pdf) == 1
    all_texts = [t[4] for t in tc.texts]
    assert not any(TRADEIN_SECTION_TITLE in s for s in all_texts)


def test_a4_fit_minimal_single_model():
    news = [_make_item("16", "128", "Black", "Sim+eSim", 65900, in_stock=True)]
    pdf, plan, _ = _render_and_validate_geometry(news, [])
    assert plan.fits_single_page is True
    assert pdf_page_count(pdf) == 1
    assert plan.metrics.body_size == MAX_BODY_FONT_SIZE


def test_a4_fit_small_catalog_balanced():
    news = [
        _make_item("14", "128", "Blue", "Sim+eSim", 46500),
        _make_item("14", "128", "Midnight", "Sim+eSim", 54900),
        _make_item("15", "128", "Black", "Sim+eSim", 58900),
        _make_item("16", "128", "White", "Sim+eSim", 65500, in_stock=True),
        _make_item("17 Pro", "256", "Silver", "eSim", 104500, in_stock=True),
        _make_item("17 Pro", "256", "Silver", "Sim+eSim", 107500),
    ]
    pdf, plan, _ = _render_and_validate_geometry(news, [])
    assert plan.fits_single_page is True
    assert pdf_page_count(pdf) == 1
    assert plan.metrics.body_size == MAX_BODY_FONT_SIZE
    assert len(plan.pages[0].left_blocks) >= 1
    assert len(plan.pages[0].right_blocks) >= 1


def test_a4_fit_realistic_live_like_85_items():
    news = _build_realistic_live_catalog()
    assert len(news) == 85
    pdf, plan, tc = _render_and_validate_geometry(news, [])
    assert plan.fits_single_page is True
    assert pdf_page_count(pdf) == 1
    # При текущем ассортименте (~85 позиций) шрифт должен оставаться крупным и комфортным
    assert plan.metrics.body_size >= 8.5
    assert plan.metrics.density == 1.0
    # Колонки сбалансированы (нет пустой половины листа)
    diff_ratio = abs(plan.left_height_pt - plan.right_height_pt) / plan.metrics.avail_h
    assert diff_ratio < 0.25, f"Unbalanced columns: left={plan.left_height_pt:.1f}, right={plan.right_height_pt:.1f}"
    # Пустого заголовка обменок нет
    assert not any(TRADEIN_SECTION_TITLE in t[4] for t in tc.texts)


def test_a4_fit_live_like_with_tradein_block():
    news = _build_realistic_live_catalog()
    trades = _build_tradein_sample(8)
    pdf, plan, tc = _render_and_validate_geometry(news, trades)
    assert plan.fits_single_page is True
    assert pdf_page_count(pdf) == 1
    assert plan.metrics.body_size >= 8.0
    all_texts = [t[4] for t in tc.texts]
    assert any(TRADEIN_SECTION_TITLE in s for s in all_texts)
    assert any("129 900" in s or "120 500" in s for s in all_texts)
    diff_ratio = abs(plan.left_height_pt - plan.right_height_pt) / plan.metrics.avail_h
    assert diff_ratio < 0.25


def test_a4_fit_expanded_catalog_140_items():
    """Расширенный каталог: 14 моделей, включая 13..18 Pro Max и 1TB (~140 позиций)."""
    news = _build_realistic_live_catalog()
    # Добавляем 13, 15 Plus, 16 Plus, 16 Pro, 16 Pro Max + 1TB у 18 Pro Max
    for col, pr in [("Midnight", 39900), ("Starlight", 40500), ("Blue", 41000)]:
        news.append(_make_item("13", "128", col, "Sim+eSim", pr))
    for col, pr in [("Black", 63900), ("Blue", 64500), ("Pink", 64900)]:
        news.append(_make_item("15 Plus", "128", col, "Sim+eSim", pr))
    for col, pr in [("Black", 71900), ("White", 72500), ("Teal", 72900), ("Ultramarine", 73500)]:
        news.append(_make_item("16 Plus", "128", col, "Sim+eSim", pr))
    for mem, base in [("128", 82900), ("256", 91900)]:
        for idx, col in enumerate(("Black Titanium", "White Titanium", "Natural Titanium", "Desert Titanium")):
            news.append(_make_item("16 Pro", mem, col, "eSim", base + idx * 1000, in_stock=(idx == 0)))
            news.append(_make_item("16 Pro", mem, col, "Sim+eSim", base + 4000 + idx * 1000))
    for mem, base in [("256", 101900), ("512", 119900)]:
        for idx, col in enumerate(("Black Titanium", "White Titanium", "Natural Titanium", "Desert Titanium")):
            news.append(_make_item("16 Pro Max", mem, col, "eSim", base + idx * 1000))
            news.append(_make_item("16 Pro Max", mem, col, "Sim+eSim", base + 5000 + idx * 1000))
    for idx, col in enumerate(("Black", "Burgundy", "Glacier", "Silver")):
        news.append(_make_item("18 Pro Max", "1TB", col, "eSim", 168900 + idx * 1500))
        news.append(_make_item("18 Pro Max", "1TB", col, "Sim+eSim", 178900 + idx * 1500))

    assert len(news) >= 135
    pdf, plan, _ = _render_and_validate_geometry(news, _build_tradein_sample(5))
    assert plan.fits_single_page is True
    assert pdf_page_count(pdf) == 1
    assert plan.metrics.body_size >= 7.0
    assert plan.left_height_pt <= plan.metrics.avail_h
    assert plan.right_height_pt <= plan.metrics.avail_h


def test_a4_fit_heavy_stress_175_items_single_page():
    """Верхний предел 1 листа A4: ~175 позиций across 16 моделей + 6 обменок — всё ещё 1 лист A4."""
    news = _build_realistic_live_catalog()
    extra_models = [
        ("13", ["128", "256"], ["Black", "White", "Blue"], ["Sim+eSim"]),
        ("14 Plus", ["128", "256"], ["Black", "Blue", "Yellow"], ["Sim+eSim"]),
        ("15 Plus", ["128", "256"], ["Black", "Blue", "Pink"], ["Sim+eSim"]),
        ("16 Plus", ["128", "256"], ["Black", "White", "Teal"], ["Sim+eSim"]),
        ("16E", ["128", "256"], ["Black", "White"], ["eSim", "Sim+eSim"]),
        ("16 Pro", ["128", "256", "512"], ["Black Titanium", "White Titanium", "Natural Titanium", "Desert Titanium"], ["eSim", "Sim+eSim"]),
        ("16 Pro Max", ["256", "512"], ["Black Titanium", "White Titanium", "Natural Titanium", "Desert Titanium"], ["eSim", "Sim+eSim"]),
    ]
    price = 40000
    for model, mems, cols, sts in extra_models:
        for mem in mems:
            for col in cols:
                for st in sts:
                    news.append(_make_item(model, mem, col, st, price, in_stock=(price % 3000 == 0)))
                    price += 500
    for model in ("17 Pro", "18 Pro Max"):
        for col in ("Black", "Silver", "Deep Blue"):
            news.append(_make_item(model, "1TB", col, "eSim", 169900))
            news.append(_make_item(model, "1TB", col, "Sim+eSim", 179900))

    assert len(news) >= 165
    pdf, plan, _ = _render_and_validate_geometry(news, _build_tradein_sample(6))
    assert plan.fits_single_page is True
    assert pdf_page_count(pdf) == 1
    assert plan.metrics.body_size >= MIN_BODY_FONT_SIZE
    assert plan.left_height_pt <= plan.metrics.avail_h
    assert plan.right_height_pt <= plan.metrics.avail_h


def test_a4_fit_overflow_210_items_switches_to_readable_two_pages():
    """При переполнении (~210 позиций, 19 моделей) вместо микрошрифта <6pt делает 2 читаемые страницы."""
    news = _build_realistic_live_catalog()
    extra_models = [
        ("13", ["128", "256"], ["Black", "White", "Blue", "Pink"], ["Sim+eSim"]),
        ("14 Plus", ["128", "256"], ["Black", "Blue", "Yellow"], ["Sim+eSim"]),
        ("15 Plus", ["128", "256"], ["Black", "Blue", "Pink"], ["Sim+eSim"]),
        ("16 Plus", ["128", "256"], ["Black", "White", "Teal"], ["Sim+eSim"]),
        ("16E", ["128", "256"], ["Black", "White"], ["eSim", "Sim+eSim"]),
        ("16 Pro", ["128", "256", "512"], ["Black Titanium", "White Titanium", "Natural Titanium", "Desert Titanium"], ["eSim", "Sim+eSim"]),
        ("16 Pro Max", ["256", "512"], ["Black Titanium", "White Titanium", "Natural Titanium", "Desert Titanium"], ["eSim", "Sim+eSim"]),
    ]
    price = 40000
    for model, mems, cols, sts in extra_models:
        for mem in mems:
            for col in cols:
                for st in sts:
                    news.append(_make_item(model, mem, col, st, price))
                    price += 500
    for model in ("17 Pro", "17 Pro Max", "18 Pro", "18 Pro Max"):
        for col in ("Black", "Silver", "Deep Blue"):
            news.append(_make_item(model, "1TB", col, "eSim", 169900))
            news.append(_make_item(model, "1TB", col, "Sim+eSim", 179900))
    for col in ("Black Titanium", "White Titanium", "Natural Titanium"):
        news.append(_make_item("15 Pro", "256", col, "eSim", 79900))
        news.append(_make_item("15 Pro", "256", col, "Sim+eSim", 83900))
    for col in ("Black Titanium", "White Titanium", "Natural Titanium", "Blue Titanium"):
        news.append(_make_item("15 Pro Max", "256", col, "eSim", 89900))
        news.append(_make_item("15 Pro Max", "256", col, "Sim+eSim", 93900))

    pdf, plan, tc = _render_and_validate_geometry(news, _build_tradein_sample(8))
    assert len(plan.pages) == 2
    assert pdf_page_count(pdf) == 2
    assert plan.metrics.body_size >= 8.0
    assert any("Стр. 1 / 2" in t[4] for t in tc.texts)
    assert any("Стр. 2 / 2" in t[4] for t in tc.texts)


def test_a4_fit_extreme_overflow_multipages_cleanly():
    """Запредельный каталог (~360 позиций) аккуратно переходит на 2+ страницы без вылезания за поля."""
    models = [
        "13", "13 Pro", "13 Pro Max",
        "14", "14 Plus", "14 Pro", "14 Pro Max",
        "15", "15 Plus", "15 Pro", "15 Pro Max",
        "16", "16 Plus", "16E", "16 Pro", "16 Pro Max",
        "17E", "17", "Air", "17 Pro", "17 Pro Max",
        "18 Pro", "18 Pro Max",
    ]
    colors = ["Black", "White", "Blue", "Pink", "Green", "Yellow"]
    news = []
    p = 35000
    for model in models:
        for mem in ("128", "256", "512"):
            for col in colors:
                news.append(_make_item(model, mem, col, "Sim+eSim", p))
                p += 200
    assert len(news) > 350
    pdf, plan, tc = _render_and_validate_geometry(news, _build_tradein_sample(8))
    assert len(plan.pages) >= 2
    assert pdf_page_count(pdf) == len(plan.pages)
    all_texts = [t[4] for t in tc.texts]
    assert any(f"Стр. 1 / {len(plan.pages)}" in s for s in all_texts)
    assert any(f"Стр. {len(plan.pages)} / {len(plan.pages)}" in s for s in all_texts)


def test_a4_fit_long_colors_and_7digit_prices_no_overlap():
    """Длинные названия цветов и 7-значные цены не наезжают друг на друга."""
    news = [
        _make_item("17 Pro Max", "1TB", "Natural Titanium", "eSim", 1150000, in_stock=True),
        _make_item("17 Pro Max", "1TB", "Natural Titanium", "Sim+eSim", 1250000, in_stock=True),
        _make_item("17 Pro Max", "1TB", "Cosmic Orange", "eSim", 1190000, in_stock=True),
        _make_item("17 Pro Max", "1TB", "Cosmic Orange", "Sim+eSim", 1290000, in_stock=False),
        _make_item("17 Pro Max", "1TB", "Natural Titanium", "2sim", 1350000, in_stock=True),
    ]
    pdf, plan, tc = _render_and_validate_geometry(news, [])
    assert plan.fits_single_page is True
    assert pdf_page_count(pdf) == 1
    assert any("1 250 000" in t[4] for t in tc.texts)


def test_a4_header_contains_msk_date_and_time():
    """В шапке отображается дата и время обновления по МСК + легенда наличия."""
    utc_dt = datetime(2026, 12, 19, 15, 30, tzinfo=timezone.utc)  # 18:30 МСК
    news = [_make_item("17", "256", "Black", "Sim+eSim", 76500, in_stock=True)]
    _, _, tc = _render_and_validate_geometry(news, [], generated_at=utc_dt)
    all_texts = [t[4] for t in tc.texts]
    assert "Обновлено: 19.12.2026, 18:30" in all_texts
    assert "В наличии" in all_texts
    assert "Под заказ" in all_texts


def test_a4_visual_stock_dots_drawn_only_for_in_stock():
    """Кружки наличия рисуются ровно для доступных ячеек (+1 в легенде шапки)."""
    news = [
        _make_item("18 Pro", "256", "Black", "eSim", 113500, in_stock=True),
        _make_item("18 Pro", "256", "Black", "Sim+eSim", 123500, in_stock=False),
        _make_item("18 Pro", "256", "Silver", "eSim", 113500, in_stock=True),
        _make_item("18 Pro", "256", "Silver", "Sim+eSim", 124900, in_stock=True),
    ]
    _, _, tc = _render_and_validate_geometry(news, [])
    # 3 ячейки in_stock + 1 точка в легенде шапки = 4 кружка
    assert len(tc.circles) == 4

