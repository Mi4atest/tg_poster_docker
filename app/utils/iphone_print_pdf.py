"""Генерация структурированного A4 PDF-прайса iPhone."""
from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from app.utils.iphone_print_price import (
    MemoryGroup,
    ModelBlock,
    PriceCell,
    TradeInRow,
    build_print_blocks,
    format_price_rub,
)
from app.utils.iphone_print_price_config import (
    COLUMN_GAP_MM,
    DATE_FONT_SIZE,
    DENSITY_LEVELS,
    FOOTER_FONT_SIZE,
    FOOTER_NOTE,
    LEGEND_FONT_SIZE,
    MAX_BODY_FONT_SIZE,
    MIN_BODY_FONT_SIZE,
    MULTIPAGE_BODY_FONT_SIZE,
    PAGE_MARGIN_BOTTOM_MM,
    PAGE_MARGIN_MM,
    PAGE_MARGIN_TOP_MM,
    STOCK_LEGEND_IN_STOCK,
    STOCK_LEGEND_ON_ORDER,
    SUBTITLE,
    SUBTITLE_FONT_SIZE,
    TITLE,
    TITLE_FONT_SIZE,
    TRADEIN_SECTION_TITLE,
)
from app.utils.time_msk import msk_now, to_msk

_FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
_FONT_REG = "PriceSans-Regular"
_FONT_BOLD = "PriceSans-Bold"
_fonts_registered = False

# Спокойная палитра: выразительная на экране телефона и контрастная на ч/б печати.
_COL_INK = (0.07, 0.09, 0.13)           # #121721 — основной текст и цены «в наличии»
_COL_MUTED = (0.35, 0.39, 0.45)         # #596373 — текст и цены «под заказ»
_COL_SUBTLE = (0.46, 0.50, 0.56)        # #75808F — подписи SIM, футер, прочерк
_COL_ACCENT = (0.12, 0.16, 0.23)        # #1E293B — левая полоса карточки модели
_COL_TRADEIN_ACCENT = (0.55, 0.33, 0.08)
_COL_CARD_BG = (0.93, 0.94, 0.96)       # #EDF0F5 — плашка заголовка модели
_COL_TRADEIN_BG = (0.96, 0.94, 0.90)    # плашка заголовка «Обменные»
_COL_ZEBRA_BG = (0.972, 0.978, 0.986)   # лёгкая зебра чётных строк
_COL_DATE_BG = (0.94, 0.95, 0.97)       # плашка даты в шапке
_COL_BORDER = (0.80, 0.83, 0.87)        # тонкие линии-разделители
_COL_STOCK_DOT = (0.09, 0.56, 0.27)     # #178F45 — зелёный кружок «в наличии»

_HEADER_H = 38.0
_FOOTER_H = 16.0
_COL_PAD_X = 4.0
_PRICE_COL_GAP = 13.0
_ACCENT_BAR_W = 2.6


@dataclass(frozen=True)
class LayoutMetrics:
    """Точные метрики вертикальной и горизонтальной вёрстки (в pt)."""

    body_size: float
    density: float
    model_title_size: float
    sub_size: float
    model_header_h: float
    sub_header_h: float
    row_h: float
    after_header_gap: float
    sub_gap: float
    block_gap: float
    dot_radius: float
    col_w: float
    avail_h: float
    price_slot_w: float
    price_col_w: float
    max_price_w: float


@dataclass(frozen=True)
class PageColumns:
    """Содержимое одной страницы (левая и правая колонки)."""

    left_blocks: Tuple[ModelBlock, ...]
    right_blocks: Tuple[ModelBlock, ...]
    tradein_rows: Tuple[TradeInRow, ...] = ()
    tradein_in_left: bool = False


@dataclass(frozen=True)
class LayoutPlan:
    """Рассчитанный план размещения каталога на A4."""

    metrics: LayoutMetrics
    pages: Tuple[PageColumns, ...]
    left_height_pt: float
    right_height_pt: float
    fits_single_page: bool


def _ensure_fonts() -> None:
    global _fonts_registered
    if _fonts_registered:
        return
    # Предпочитаем Inter (чище цифры и компактнее на A4); fallback на DejaVuSans.
    candidates = [
        (_FONTS_DIR / "Inter-Regular.ttf", _FONTS_DIR / "Inter-Bold.ttf"),
        (_FONTS_DIR / "DejaVuSans.ttf", _FONTS_DIR / "DejaVuSans-Bold.ttf"),
    ]
    for reg_path, bold_path in candidates:
        if reg_path.is_file() and bold_path.is_file():
            pdfmetrics.registerFont(TTFont(_FONT_REG, str(reg_path)))
            pdfmetrics.registerFont(TTFont(_FONT_BOLD, str(bold_path)))
            _fonts_registered = True
            return
    raise FileNotFoundError(
        f"Шрифты не найдены в {_FONTS_DIR}. Нужны Inter или DejaVuSans (.ttf)"
    )


def _baseline_centered(y_bottom: float, height: float, font: str, size: float) -> float:
    """Базовая линия, чтобы текст был визуально по центру полосы [y_bottom, y_bottom + height]."""
    ascent = pdfmetrics.getAscent(font) / 1000.0 * size
    descent = abs(pdfmetrics.getDescent(font) / 1000.0 * size)
    # Оптическое центрирование по высоте прописных (~0.75 ascent)
    cap_h = ascent * 0.78
    return y_bottom + (height - cap_h) / 2.0 + descent * 0.05


def _truncate_text(text: str, font: str, size: float, max_width: float) -> str:
    if max_width <= 0:
        return ""
    if pdfmetrics.stringWidth(text, font, size) <= max_width:
        return text
    ell = "…"
    trimmed = text
    while trimmed and pdfmetrics.stringWidth(trimmed + ell, font, size) > max_width:
        trimmed = trimmed[:-1]
    return (trimmed.rstrip() + ell) if trimmed else ell


def _page_geometry() -> Tuple[float, float, float, float, float, float, float, float]:
    """Возвращает (page_w, page_h, margin_x, margin_top, margin_bottom, gap, col_w, avail_h)."""
    page_w, page_h = A4
    margin_x = PAGE_MARGIN_MM * mm
    margin_top = PAGE_MARGIN_TOP_MM * mm
    margin_bottom = PAGE_MARGIN_BOTTOM_MM * mm
    gap = COLUMN_GAP_MM * mm
    usable_w = page_w - 2.0 * margin_x
    col_w = (usable_w - gap) / 2.0
    y_content_top = page_h - margin_top - _HEADER_H
    y_content_bottom = margin_bottom + _FOOTER_H
    avail_h = y_content_top - y_content_bottom
    return page_w, page_h, margin_x, margin_top, margin_bottom, gap, col_w, avail_h


def _max_formatted_price(
    blocks: Sequence[ModelBlock],
    tradein_rows: Sequence[TradeInRow],
) -> str:
    """Образец самой длинной цены в каталоге (минимум 6 цифр для стабильного выравнивания)."""
    longest = "999 999"
    for b in blocks:
        for g in b.groups:
            for r in g.rows:
                for cell in r.cells:
                    if cell is not None:
                        s = format_price_rub(cell.price_rub)
                        if len(s) > len(longest):
                            longest = s
    for tr in tradein_rows:
        s = format_price_rub(tr.price_rub)
        if len(s) > len(longest):
            longest = s
    return longest


def _build_metrics(
    body_size: float,
    density: float,
    col_w: float,
    avail_h: float,
    sample_price: str,
) -> LayoutMetrics:
    model_title_size = round(min(11.2, max(7.2, body_size + 0.7)), 2)
    sub_size = round(min(8.8, max(5.8, body_size - 0.9)), 2)
    model_header_h = model_title_size + 5.8 * density
    sub_header_h = sub_size + 4.2 * density
    row_h = body_size + 3.8 * density
    after_header_gap = 1.5 * density
    sub_gap = 2.6 * density
    block_gap = 6.5 * density
    dot_radius = max(1.55, min(2.25, body_size * 0.23))

    max_price_w = pdfmetrics.stringWidth(sample_price, _FONT_BOLD, body_size)
    dot_area_w = dot_radius * 2.0 + 4.2
    price_slot_w = max_price_w + dot_area_w
    sim_hdr_w = max(
        pdfmetrics.stringWidth("eSim", _FONT_BOLD, sub_size),
        pdfmetrics.stringWidth("Sim+eSim", _FONT_BOLD, sub_size),
        pdfmetrics.stringWidth("2sim", _FONT_BOLD, sub_size),
    )
    price_col_w = max(price_slot_w, sim_hdr_w + 2.0)

    return LayoutMetrics(
        body_size=body_size,
        density=density,
        model_title_size=model_title_size,
        sub_size=sub_size,
        model_header_h=model_header_h,
        sub_header_h=sub_header_h,
        row_h=row_h,
        after_header_gap=after_header_gap,
        sub_gap=sub_gap,
        block_gap=block_gap,
        dot_radius=dot_radius,
        col_w=col_w,
        avail_h=avail_h,
        price_slot_w=price_slot_w,
        price_col_w=price_col_w,
        max_price_w=max_price_w,
    )


def _can_inline_single_group_header(block: ModelBlock, m: LayoutMetrics) -> bool:
    """Можно ли объединить память и заголовки SIM прямо в плашку модели (когда 1 объём памяти)."""
    if len(block.groups) != 1:
        return False
    group = block.groups[0]
    two_cols = len(group.storage_columns) >= 2
    combined_title = f"{block.title} · {group.memory_label}"
    title_w = pdfmetrics.stringWidth(combined_title, _FONT_BOLD, m.model_title_size)
    left_used = _ACCENT_BAR_W + 4.5 + title_w + 6.0
    if two_cols:
        sim_left = m.col_w - _COL_PAD_X - 2.0 * m.price_col_w - _PRICE_COL_GAP
    else:
        sim_w = pdfmetrics.stringWidth(group.storage_columns[0], _FONT_BOLD, m.sub_size)
        sim_left = m.col_w - _COL_PAD_X - max(m.price_slot_w, sim_w)
    return left_used <= sim_left


def _memory_group_height(group: MemoryGroup, m: LayoutMetrics, *, inline_header: bool = False) -> float:
    hdr_h = 0.0 if inline_header else m.sub_header_h
    return hdr_h + len(group.rows) * m.row_h


def _model_block_height(block: ModelBlock, m: LayoutMetrics) -> float:
    if not block.groups:
        return m.model_header_h
    if _can_inline_single_group_header(block, m):
        return m.model_header_h + _memory_group_height(block.groups[0], m, inline_header=True)
    groups_h = sum(_memory_group_height(g, m) for g in block.groups)
    gaps_h = max(0, len(block.groups) - 1) * m.sub_gap
    return m.model_header_h + m.after_header_gap + groups_h + gaps_h


def _tradein_block_height(tradein_rows: Sequence[TradeInRow], m: LayoutMetrics) -> float:
    if not tradein_rows:
        return 0.0
    return m.model_header_h + m.after_header_gap + len(tradein_rows) * m.row_h


def _stack_height(heights: Sequence[float], gap: float) -> float:
    non_zero = [h for h in heights if h > 0]
    if not non_zero:
        return 0.0
    return sum(non_zero) + max(0, len(non_zero) - 1) * gap


def _fits_column_width(
    blocks: Sequence[ModelBlock],
    tradein_rows: Sequence[TradeInRow],
    m: LayoutMetrics,
) -> bool:
    """Проверяет, что стандартные подписи цветов и цен не упираются друг в друга."""
    # Доступная ширина для текста в 1- и 2-колоночных таблицах.
    avail_1col = m.col_w - 2.0 * _COL_PAD_X - m.price_slot_w - 6.0
    avail_2col = m.col_w - 2.0 * _COL_PAD_X - 2.0 * m.price_col_w - _PRICE_COL_GAP - 6.0
    if avail_2col < 40.0 or avail_1col < 60.0:
        return False

    for block in blocks:
        for group in block.groups:
            limit = avail_2col if len(group.storage_columns) >= 2 else avail_1col
            for row in group.rows:
                w = pdfmetrics.stringWidth(row.label, _FONT_BOLD, m.body_size)
                # Игнорируем экстремально искусственные 40+ символьные цвета — они
                # безопасно обрежутся многоточием, не сжимая весь лист.
                if len(row.label) <= 24 and w > limit:
                    return False

    for tr in tradein_rows:
        label = _tradein_row_label(tr)
        if len(label) <= 32 and pdfmetrics.stringWidth(label, _FONT_BOLD, m.body_size) > avail_1col:
            return False

    return True


def choose_column_split(
    blocks: Sequence[ModelBlock],
    tradein_rows: Sequence[TradeInRow],
    m: LayoutMetrics,
) -> Tuple[int, float, float]:
    """
    Находит оптимальный индекс разделения `split_idx` на левую и правую колонки,
    сохраняя естественный порядок моделей (левая сверху вниз → правая сверху вниз).
    """
    n = len(blocks)
    block_hs = [_model_block_height(b, m) for b in blocks]
    tradein_h = _tradein_block_height(tradein_rows, m)

    if n == 0:
        return 0, 0.0, tradein_h
    if n == 1:
        if tradein_h > 0:
            return 1, block_hs[0], tradein_h
        return 1, block_hs[0], 0.0

    best_idx = 1
    best_key: Optional[Tuple[float, float]] = None
    # Не оставляем левую колонку пустой, когда есть >= 2 моделей.
    for split_idx in range(1, n + 1):
        left_h = _stack_height(block_hs[:split_idx], m.block_gap)
        right_parts = list(block_hs[split_idx:])
        if tradein_h > 0:
            right_parts.append(tradein_h)
        right_h = _stack_height(right_parts, m.block_gap)
        # Если правая совсем пустая, а моделей >= 2 — штрафуем, чтобы использовать обе колонки.
        empty_penalty = 1000.0 if (right_h == 0.0 and n >= 2) else 0.0
        key = (max(left_h, right_h) + empty_penalty, abs(left_h - right_h))
        if best_key is None or key < best_key:
            best_key = key
            best_idx = split_idx

    left_h = _stack_height(block_hs[:best_idx], m.block_gap)
    right_parts = list(block_hs[best_idx:])
    if tradein_h > 0:
        right_parts.append(tradein_h)
    right_h = _stack_height(right_parts, m.block_gap)
    return best_idx, left_h, right_h


def _paginate_blocks(
    blocks: Sequence[ModelBlock],
    tradein_rows: Sequence[TradeInRow],
    m: LayoutMetrics,
) -> Tuple[PageColumns, ...]:
    """Разбивка на 2+ страницы, если каталог экстремально велик (300+ позиций)."""
    pages: List[PageColumns] = []
    cur_left: List[ModelBlock] = []
    cur_right: List[ModelBlock] = []
    left_h = 0.0
    right_h = 0.0
    side = "left"

    def flush(tr_rows: Sequence[TradeInRow] = (), tr_left: bool = False) -> None:
        nonlocal cur_left, cur_right, left_h, right_h, side
        if cur_left or cur_right or tr_rows:
            pages.append(
                PageColumns(
                    left_blocks=tuple(cur_left),
                    right_blocks=tuple(cur_right),
                    tradein_rows=tuple(tr_rows),
                    tradein_in_left=tr_left,
                )
            )
        cur_left = []
        cur_right = []
        left_h = 0.0
        right_h = 0.0
        side = "left"

    for block in blocks:
        bh = _model_block_height(block, m)
        if side == "left":
            needed = bh if not cur_left else (left_h + m.block_gap + bh)
            if not cur_left or needed <= m.avail_h:
                cur_left.append(block)
                left_h = needed
                continue
            side = "right"

        needed = bh if not cur_right else (right_h + m.block_gap + bh)
        if not cur_right or needed <= m.avail_h:
            cur_right.append(block)
            right_h = needed
            continue

        flush()
        cur_left.append(block)
        left_h = bh
        side = "left"

    if tradein_rows:
        th = _tradein_block_height(tradein_rows, m)
        needed_r = th if not cur_right else (right_h + m.block_gap + th)
        if needed_r <= m.avail_h:
            flush(tr_rows=tradein_rows, tr_left=False)
        else:
            flush()
            flush(tr_rows=tradein_rows, tr_left=True)
    else:
        flush()

    if not pages:
        pages.append(PageColumns(left_blocks=(), right_blocks=(), tradein_rows=()))
    return tuple(pages)


def compute_pdf_layout(
    blocks: Sequence[ModelBlock],
    tradein_rows: Sequence[TradeInRow],
) -> LayoutPlan:
    """Подбирает максимальный читаемый кегль и баланс колонок на A4."""
    _ensure_fonts()
    _, _, _, _, _, _, col_w, avail_h = _page_geometry()
    sample_price = _max_formatted_price(blocks, tradein_rows)

    # Приоритет: максимально читаемый кегль; при одном кегле — максимально свободные отступы.
    # Для крупных кеглей не допускаем чрезмерно тесную плотность, чтобы строки не слипались.
    steps = int(round((MAX_BODY_FONT_SIZE - MIN_BODY_FONT_SIZE) / 0.25))

    for i in range(steps + 1):
        size = round(MAX_BODY_FONT_SIZE - i * 0.25, 2)
        min_density = 0.85 if size >= 8.5 else (0.72 if size >= 7.5 else 0.50)
        for density in DENSITY_LEVELS:
            if density < min_density:
                continue
            m = _build_metrics(size, density, col_w, avail_h, sample_price)
            if not _fits_column_width(blocks, tradein_rows, m):
                continue
            split_idx, left_h, right_h = choose_column_split(blocks, tradein_rows, m)
            if max(left_h, right_h) <= avail_h:
                page = PageColumns(
                    left_blocks=tuple(blocks[:split_idx]),
                    right_blocks=tuple(blocks[split_idx:]),
                    tradein_rows=tuple(tradein_rows),
                )
                return LayoutPlan(
                    metrics=m,
                    pages=(page,),
                    left_height_pt=left_h,
                    right_height_pt=right_h,
                    fits_single_page=True,
                )

    # Последняя попытка на минимальном кегле и самой компактной плотности.
    min_m = _build_metrics(MIN_BODY_FONT_SIZE, DENSITY_LEVELS[-1], col_w, avail_h, sample_price)
    split_idx, left_h, right_h = choose_column_split(blocks, tradein_rows, min_m)
    if max(left_h, right_h) <= avail_h:
        page = PageColumns(
            left_blocks=tuple(blocks[:split_idx]),
            right_blocks=tuple(blocks[split_idx:]),
            tradein_rows=tuple(tradein_rows),
        )
        return LayoutPlan(
            metrics=min_m,
            pages=(page,),
            left_height_pt=left_h,
            right_height_pt=right_h,
            fits_single_page=True,
        )

    # Экстремальное переполнение (300+ позиций) — аккуратный многостраничный режим.
    mp_m = _build_metrics(MULTIPAGE_BODY_FONT_SIZE, 0.9, col_w, avail_h, sample_price)
    pages = _paginate_blocks(blocks, tradein_rows, mp_m)
    first_left_h = _stack_height(
        [_model_block_height(b, mp_m) for b in pages[0].left_blocks], mp_m.block_gap
    )
    first_right_parts = [_model_block_height(b, mp_m) for b in pages[0].right_blocks]
    if pages[0].tradein_rows and not pages[0].tradein_in_left:
        first_right_parts.append(_tradein_block_height(pages[0].tradein_rows, mp_m))
    first_right_h = _stack_height(first_right_parts, mp_m.block_gap)
    return LayoutPlan(
        metrics=mp_m,
        pages=pages,
        left_height_pt=first_left_h,
        right_height_pt=first_right_h,
        fits_single_page=len(pages) == 1,
    )


def _tradein_row_label(row: TradeInRow) -> str:
    return f"{row.model_label} · {row.memory_label} · {row.storage}"


def _draw_header(
    c: canvas.Canvas,
    page_w: float,
    page_h: float,
    margin_x: float,
    margin_top: float,
    date_label: str,
) -> float:
    """Рисует шапку страницы с датой актуальности и легендой наличия."""
    top_y = page_h - margin_top
    right_x = page_w - margin_x

    # Заголовок слева
    c.setFillColorRGB(*_COL_INK)
    c.setFont(_FONT_BOLD, TITLE_FONT_SIZE)
    c.drawString(margin_x, top_y - 12.5, TITLE)

    # Подзаголовок слева
    c.setFillColorRGB(*_COL_MUTED)
    c.setFont(_FONT_REG, SUBTITLE_FONT_SIZE)
    c.drawString(margin_x, top_y - 25.5, SUBTITLE)

    # Плашка с датой/временем справа сверху
    date_w = pdfmetrics.stringWidth(date_label, _FONT_BOLD, DATE_FONT_SIZE)
    badge_pad_x = 6.5
    badge_h = 15.0
    badge_w = date_w + 2.0 * badge_pad_x
    badge_x = right_x - badge_w
    badge_y = top_y - badge_h

    c.setFillColorRGB(*_COL_DATE_BG)
    c.setStrokeColorRGB(*_COL_BORDER)
    c.setLineWidth(0.5)
    c.roundRect(badge_x, badge_y, badge_w, badge_h, 3.0, stroke=1, fill=1)

    c.setFillColorRGB(*_COL_INK)
    c.setFont(_FONT_BOLD, DATE_FONT_SIZE)
    date_base = _baseline_centered(badge_y, badge_h, _FONT_BOLD, DATE_FONT_SIZE)
    c.drawString(badge_x + badge_pad_x, date_base, date_label)

    # Легенда наличия справа под датой
    legend_y = top_y - 26.5
    on_order_w = pdfmetrics.stringWidth(STOCK_LEGEND_ON_ORDER, _FONT_REG, LEGEND_FONT_SIZE)
    in_stock_w = pdfmetrics.stringWidth(STOCK_LEGEND_IN_STOCK, _FONT_BOLD, LEGEND_FONT_SIZE)
    dot_r = 2.3

    on_order_x = right_x - on_order_w
    c.setFillColorRGB(*_COL_MUTED)
    c.setFont(_FONT_REG, LEGEND_FONT_SIZE)
    c.drawString(on_order_x, legend_y, STOCK_LEGEND_ON_ORDER)

    sep_gap = 11.0
    in_stock_x = on_order_x - sep_gap - in_stock_w
    c.setFillColorRGB(*_COL_INK)
    c.setFont(_FONT_BOLD, LEGEND_FONT_SIZE)
    c.drawString(in_stock_x, legend_y, STOCK_LEGEND_IN_STOCK)

    dot_cx = in_stock_x - 3.5 - dot_r
    dot_cy = legend_y + LEGEND_FONT_SIZE * 0.34
    c.setFillColorRGB(*_COL_STOCK_DOT)
    c.circle(dot_cx, dot_cy, dot_r, stroke=0, fill=1)

    # Горизонтальная линия-разделитель под шапкой
    line_y = top_y - 33.0
    c.setStrokeColorRGB(*_COL_BORDER)
    c.setLineWidth(0.75)
    c.line(margin_x, line_y, right_x, line_y)

    return top_y - _HEADER_H


def _draw_footer(
    c: canvas.Canvas,
    page_w: float,
    margin_x: float,
    margin_bottom: float,
    page_idx: int,
    total_pages: int,
) -> None:
    right_x = page_w - margin_x
    line_y = margin_bottom + 11.5
    c.setStrokeColorRGB(*_COL_BORDER)
    c.setLineWidth(0.5)
    c.line(margin_x, line_y, right_x, line_y)

    c.setFillColorRGB(*_COL_SUBTLE)
    c.setFont(_FONT_REG, FOOTER_FONT_SIZE)
    c.drawString(margin_x, margin_bottom + 2.5, FOOTER_NOTE)

    if total_pages > 1:
        c.drawRightString(right_x, margin_bottom + 2.5, f"Стр. {page_idx} / {total_pages}")


def _draw_card_header(
    c: canvas.Canvas,
    title: str,
    x: float,
    y_top: float,
    col_w: float,
    m: LayoutMetrics,
    *,
    bg_color: Tuple[float, float, float] = _COL_CARD_BG,
    accent_color: Tuple[float, float, float] = _COL_ACCENT,
) -> float:
    """Рисует плашку заголовка модели с акцентной полоской слева."""
    y_bottom = y_top - m.model_header_h

    c.setFillColorRGB(*bg_color)
    c.rect(x, y_bottom, col_w, m.model_header_h, stroke=0, fill=1)

    c.setFillColorRGB(*accent_color)
    c.rect(x, y_bottom, _ACCENT_BAR_W, m.model_header_h, stroke=0, fill=1)

    c.setFillColorRGB(*_COL_INK)
    c.setFont(_FONT_BOLD, m.model_title_size)
    text_x = x + _ACCENT_BAR_W + 4.5
    max_w = col_w - _ACCENT_BAR_W - 8.5
    safe_title = _truncate_text(title, _FONT_BOLD, m.model_title_size, max_w)
    base_y = _baseline_centered(y_bottom, m.model_header_h, _FONT_BOLD, m.model_title_size)
    c.drawString(text_x, base_y, safe_title)

    return y_bottom


def _draw_price_cell(
    c: canvas.Canvas,
    cell: Optional[PriceCell],
    x_right: float,
    y_bottom: float,
    m: LayoutMetrics,
) -> None:
    """Рисует одну ячейку цены: по правому краю + маркер наличия на фиксированной оси."""
    if cell is None:
        c.setFillColorRGB(*_COL_SUBTLE)
        c.setFont(_FONT_REG, m.body_size)
        base_y = _baseline_centered(y_bottom, m.row_h, _FONT_REG, m.body_size)
        c.drawRightString(x_right, base_y, "—")
        return

    price_str = format_price_rub(cell.price_rub)
    if cell.in_stock:
        font = _FONT_BOLD
        c.setFillColorRGB(*_COL_INK)
    else:
        font = _FONT_REG
        c.setFillColorRGB(*_COL_MUTED)

    c.setFont(font, m.body_size)
    base_y = _baseline_centered(y_bottom, m.row_h, font, m.body_size)
    c.drawRightString(x_right, base_y, price_str)

    if cell.in_stock:
        dot_cx = x_right - m.max_price_w - 3.2 - m.dot_radius
        dot_cy = y_bottom + m.row_h / 2.0
        c.setFillColorRGB(*_COL_STOCK_DOT)
        c.circle(dot_cx, dot_cy, m.dot_radius, stroke=0, fill=1)


def _draw_memory_group(
    c: canvas.Canvas,
    group: MemoryGroup,
    x: float,
    y_top: float,
    m: LayoutMetrics,
    *,
    skip_sub_header: bool = False,
) -> float:
    """Рисует подзаголовок памяти (и заголовки типов SIM) + строки цветов/цен."""
    two_cols = len(group.storage_columns) >= 2
    x_right = x + m.col_w - _COL_PAD_X
    x_p2 = x_right
    x_p1 = x_right - m.price_col_w - _PRICE_COL_GAP if two_cols else x_right

    if skip_sub_header:
        sub_bottom = y_top
    else:
        # Подзаголовок: память слева, типы SIM над колонками цен
        sub_bottom = y_top - m.sub_header_h
        sub_base = _baseline_centered(sub_bottom, m.sub_header_h, _FONT_BOLD, m.sub_size)

        c.setFillColorRGB(*_COL_INK)
        c.setFont(_FONT_BOLD, m.sub_size)
        c.drawString(x + _COL_PAD_X, sub_base, group.memory_label)

        c.setFillColorRGB(*_COL_SUBTLE)
        c.setFont(_FONT_BOLD, m.sub_size)
        if two_cols:
            c.drawRightString(x_p1, sub_base, group.storage_columns[0])
            c.drawRightString(x_p2, sub_base, group.storage_columns[1])
        else:
            c.drawRightString(x_p2, sub_base, group.storage_columns[0])

        # Тонкая линия под подзаголовком памяти
        c.setStrokeColorRGB(*_COL_BORDER)
        c.setLineWidth(0.45)
        c.line(x, sub_bottom, x + m.col_w, sub_bottom)

    if two_cols:
        color_max_w = (x_p1 - m.price_col_w - 5.0) - (x + _COL_PAD_X)
    else:
        color_max_w = (x_p2 - m.price_slot_w - 5.0) - (x + _COL_PAD_X)

    y = sub_bottom
    for idx, row in enumerate(group.rows):
        row_bottom = y - m.row_h
        if idx % 2 == 1:
            c.setFillColorRGB(*_COL_ZEBRA_BG)
            c.rect(x, row_bottom, m.col_w, m.row_h, stroke=0, fill=1)

        label_font = _FONT_REG
        label_col = _COL_INK if row.any_in_stock else _COL_MUTED
        c.setFillColorRGB(*label_col)
        c.setFont(label_font, m.body_size)
        safe_label = _truncate_text(row.label, label_font, m.body_size, color_max_w)
        base_y = _baseline_centered(row_bottom, m.row_h, label_font, m.body_size)
        c.drawString(x + _COL_PAD_X, base_y, safe_label)

        if two_cols:
            cell0 = row.cells[0] if len(row.cells) > 0 else None
            cell1 = row.cells[1] if len(row.cells) > 1 else None
            if row.extra_storage:
                # Доп. строка (например 2sim): пусто в 1-й колонке, цена во 2-й без лишнего прочерка.
                _draw_price_cell(c, cell1, x_p2, row_bottom, m)
            else:
                _draw_price_cell(c, cell0, x_p1, row_bottom, m)
                _draw_price_cell(c, cell1, x_p2, row_bottom, m)
        else:
            cell0 = row.cells[0] if row.cells else None
            _draw_price_cell(c, cell0, x_p2, row_bottom, m)

        y = row_bottom

    return y


def _draw_model_block(
    c: canvas.Canvas,
    block: ModelBlock,
    x: float,
    y_top: float,
    m: LayoutMetrics,
) -> float:
    if _can_inline_single_group_header(block, m):
        group = block.groups[0]
        combined_title = f"{block.title} · {group.memory_label}"
        y = _draw_card_header(c, combined_title, x, y_top, m.col_w, m)
        # Подписи колонок SIM прямо в правой части плашки заголовка модели
        two_cols = len(group.storage_columns) >= 2
        x_right = x + m.col_w - _COL_PAD_X
        x_p2 = x_right
        x_p1 = x_right - m.price_col_w - _PRICE_COL_GAP if two_cols else x_right
        sim_base = _baseline_centered(y, m.model_header_h, _FONT_BOLD, m.sub_size)
        c.setFillColorRGB(*_COL_SUBTLE)
        c.setFont(_FONT_BOLD, m.sub_size)
        if two_cols:
            c.drawRightString(x_p1, sim_base, group.storage_columns[0])
            c.drawRightString(x_p2, sim_base, group.storage_columns[1])
        else:
            c.drawRightString(x_p2, sim_base, group.storage_columns[0])
        return _draw_memory_group(c, group, x, y, m, skip_sub_header=True)

    y = _draw_card_header(c, block.title, x, y_top, m.col_w, m)
    if not block.groups:
        return y
    y -= m.after_header_gap
    for g_idx, group in enumerate(block.groups):
        if g_idx > 0:
            y -= m.sub_gap
        y = _draw_memory_group(c, group, x, y, m)
    return y


def _draw_tradein_block(
    c: canvas.Canvas,
    rows: Sequence[TradeInRow],
    x: float,
    y_top: float,
    m: LayoutMetrics,
) -> float:
    if not rows:
        return y_top
    y = _draw_card_header(
        c,
        TRADEIN_SECTION_TITLE,
        x,
        y_top,
        m.col_w,
        m,
        bg_color=_COL_TRADEIN_BG,
        accent_color=_COL_TRADEIN_ACCENT,
    )
    y -= m.after_header_gap

    x_right = x + m.col_w - _COL_PAD_X
    label_max_w = (x_right - m.price_slot_w - 5.0) - (x + _COL_PAD_X)

    for idx, row in enumerate(rows):
        row_bottom = y - m.row_h
        if idx % 2 == 1:
            c.setFillColorRGB(*_COL_ZEBRA_BG)
            c.rect(x, row_bottom, m.col_w, m.row_h, stroke=0, fill=1)

        label_text = _truncate_text(_tradein_row_label(row), _FONT_REG, m.body_size, label_max_w)
        c.setFillColorRGB(*(_COL_INK if row.in_stock else _COL_MUTED))
        c.setFont(_FONT_REG, m.body_size)
        base_y = _baseline_centered(row_bottom, m.row_h, _FONT_REG, m.body_size)
        c.drawString(x + _COL_PAD_X, base_y, label_text)

        _draw_price_cell(
            c,
            PriceCell(price_rub=row.price_rub, in_stock=row.in_stock),
            x_right,
            row_bottom,
            m,
        )
        y = row_bottom

    return y


def _render_plan_to_canvas(
    c: canvas.Canvas,
    plan: LayoutPlan,
    *,
    date_label: str,
) -> None:
    page_w, page_h, margin_x, margin_top, margin_bottom, gap, col_w, _ = _page_geometry()
    m = plan.metrics
    left_x = margin_x
    right_x = margin_x + col_w + gap
    total_pages = len(plan.pages)

    for page_idx, page in enumerate(plan.pages, start=1):
        y_top = _draw_header(c, page_w, page_h, margin_x, margin_top, date_label)

        # Левая колонка
        y_left = y_top
        for idx, block in enumerate(page.left_blocks):
            if idx > 0:
                y_left -= m.block_gap
            y_left = _draw_model_block(c, block, left_x, y_left, m)
        if page.tradein_rows and page.tradein_in_left:
            if page.left_blocks:
                y_left -= m.block_gap
            _draw_tradein_block(c, page.tradein_rows, left_x, y_left, m)

        # Правая колонка
        y_right = y_top
        for idx, block in enumerate(page.right_blocks):
            if idx > 0:
                y_right -= m.block_gap
            y_right = _draw_model_block(c, block, right_x, y_right, m)
        if page.tradein_rows and not page.tradein_in_left:
            if page.right_blocks:
                y_right -= m.block_gap
            _draw_tradein_block(c, page.tradein_rows, right_x, y_right, m)

        _draw_footer(c, page_w, margin_x, margin_bottom, page_idx, total_pages)
        c.showPage()


def format_price_date_label(generated_at: Optional[datetime] = None) -> str:
    """Подпись актуальности прайса по МСК: 'Обновлено: 19.12.2026, 18:30'."""
    dt = to_msk(generated_at) if generated_at is not None else msk_now()
    return f"Обновлено: {dt.strftime('%d.%m.%Y, %H:%M')}"


def build_iphone_price_pdf_bytes(
    new_products: Optional[List[dict]] = None,
    tradein_products: Optional[List[dict]] = None,
    *,
    generated_at: Optional[datetime] = None,
) -> bytes:
    """Собирает структурированный A4 PDF-прайс в память."""
    _ensure_fonts()
    blocks, tradein_rows = build_print_blocks(new_products, tradein_products)
    plan = compute_pdf_layout(blocks, tradein_rows)
    date_label = format_price_date_label(generated_at)

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(TITLE)
    _render_plan_to_canvas(c, plan, date_label=date_label)
    c.save()
    return buf.getvalue()


def pdf_page_count(pdf_bytes: bytes) -> int:
    """Грубая проверка числа страниц по маркерам PDF."""
    return pdf_bytes.count(b"/Type /Page") - pdf_bytes.count(b"/Type /Pages")
