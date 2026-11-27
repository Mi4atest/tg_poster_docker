"""Локальный рендерер PNG-графиков динамики цен Avito на Pillow."""
from __future__ import annotations

import io
import math
import os
from typing import Optional, Sequence

from PIL import Image, ImageDraw, ImageFont

from app.utils.market_daily import (
    AggregatedMarketSeries,
    CHART_PERIOD_LABELS,
    MarketSeriesPoint,
    QUALITY_SOFT,
)

CHART_WIDTH = 1200
CHART_HEIGHT = 640

_BG = (255, 255, 255, 255)
_PLOT_BG = (248, 250, 252, 255)
_BORDER = (226, 232, 240, 255)
_GRID = (226, 232, 240, 255)
_TEXT_MAIN = (15, 23, 42, 255)
_TEXT_MUTED = (100, 116, 139, 255)
_LINE_BLUE = (37, 99, 235, 255)
_LINE_GAP = (147, 197, 253, 255)
_BAND_BLUE = (37, 99, 235, 38)
_SHOP_ORANGE = (234, 88, 12, 255)
_SHOP_BAND = (234, 88, 12, 26)
_GREEN = (22, 163, 74, 255)
_RED = (220, 38, 38, 255)
_WHITE = (255, 255, 255, 255)

_FONT_CACHE: dict[tuple[int, bool], ImageFont.ImageFont] = {}

_GRANULARITY_RU = {
    "day": "по дням",
    "week": "по неделям (медиана)",
    "month": "по месяцам (медиана)",
}


def _font_candidates(bold: bool) -> tuple[str, ...]:
    base = os.path.join(os.path.dirname(__file__), "..", "..", "assets", "fonts")
    if bold:
        return (
            os.path.join(base, "Inter-Bold.ttf"),
            os.path.join(base, "DejaVuSans-Bold.ttf"),
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        )
    return (
        os.path.join(base, "Inter-Regular.ttf"),
        os.path.join(base, "DejaVuSans.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    )


def _load_font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    key = (size, bold)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    for path in _font_candidates(bold):
        if os.path.isfile(path):
            try:
                font = ImageFont.truetype(path, size)
                _FONT_CACHE[key] = font
                return font
            except Exception:
                continue
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _rub(value: int) -> str:
    return f"{int(value):,}".replace(",", " ") + " ₽"


def _rub_short(value: int) -> str:
    val = int(value)
    if abs(val) >= 10_000:
        if val % 1_000 == 0:
            return f"{val // 1_000}к"
        return f"{val / 1_000:.1f}к".replace(".0к", "к")
    return f"{val:,}".replace(",", " ")


def _nice_step(span: float, target_ticks: int = 5) -> int:
    if span <= 0:
        return 1_000
    raw = span / max(1, target_ticks)
    candidates = (
        250,
        500,
        1_000,
        2_000,
        2_500,
        5_000,
        10_000,
        15_000,
        20_000,
        25_000,
        50_000,
        100_000,
    )
    for step in candidates:
        if step >= raw:
            return step
    return int(math.ceil(raw / 50_000.0) * 50_000)


def _draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    fill: tuple[int, int, int, int],
    width: int = 2,
    dash: int = 10,
    gap: int = 7,
) -> None:
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length <= 1e-6:
        return
    ux = dx / length
    uy = dy / length
    pos = 0.0
    while pos < length:
        end = min(pos + dash, length)
        draw.line(
            [
                (x1 + ux * pos, y1 + uy * pos),
                (x1 + ux * end, y1 + uy * end),
            ],
            fill=fill,
            width=width,
        )
        pos += dash + gap


def _text_size(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return int(bbox[2] - bbox[0]), int(bbox[3] - bbox[1])


def _draw_pill_label(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    text: str,
    font: ImageFont.ImageFont,
    *,
    bg: tuple[int, int, int, int],
    fg: tuple[int, int, int, int],
    border: Optional[tuple[int, int, int, int]] = None,
    bounds: tuple[int, int, int, int],
    align: str = "center",
) -> tuple[int, int, int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = int(bbox[2] - bbox[0])
    th = int(bbox[3] - bbox[1])
    pad_x = 11
    pad_y = 6
    box_w = tw + pad_x * 2
    box_h = th + pad_y * 2

    if align == "right":
        left = int(round(x - box_w))
    elif align == "left":
        left = int(round(x))
    else:
        left = int(round(x - box_w / 2))
    top = int(round(y - box_h / 2))

    min_x, min_y, max_x, max_y = bounds
    left = max(min_x, min(left, max_x - box_w))
    top = max(min_y, min(top, max_y - box_h))
    rect = (left, top, left + box_w, top + box_h)

    draw.rounded_rectangle(rect, radius=8, fill=bg, outline=border, width=1 if border else 0)
    draw.text((left + pad_x - bbox[0], top + pad_y - bbox[1]), text, font=font, fill=fg)
    return rect


def _rects_overlap(
    a: tuple[int, int, int, int],
    b: tuple[int, int, int, int],
    *,
    pad: int = 4,
) -> bool:
    return not (
        a[2] + pad < b[0]
        or b[2] + pad < a[0]
        or a[3] + pad < b[1]
        or b[3] + pad < a[1]
    )


def _compute_x_coords(
    points: Sequence[MarketSeriesPoint],
    left: int,
    right: int,
) -> list[float]:
    n = len(points)
    if n == 0:
        return []
    if n == 1:
        return [(left + right) / 2.0]
    first_ord = points[0].end_date.toordinal()
    last_ord = points[-1].end_date.toordinal()
    span = last_ord - first_ord
    if span <= 0:
        step = (right - left) / (n - 1)
        return [left + i * step for i in range(n)]
    return [
        left + ((pt.end_date.toordinal() - first_ord) / span) * (right - left)
        for pt in points
    ]


def _pick_x_tick_indices(
    xs: Sequence[float],
    *,
    min_gap_px: float = 115.0,
) -> list[int]:
    n = len(xs)
    if n <= 1:
        return list(range(n))
    if n <= 6:
        picked = [0]
        for idx in range(1, n - 1):
            if xs[idx] - xs[picked[-1]] >= min_gap_px and xs[-1] - xs[idx] >= min_gap_px * 0.7:
                picked.append(idx)
        picked.append(n - 1)
        return picked

    picked = [0]
    for idx in range(1, n - 1):
        if xs[idx] - xs[picked[-1]] >= min_gap_px and xs[-1] - xs[idx] >= min_gap_px * 0.8:
            picked.append(idx)
    picked.append(n - 1)
    return picked


def render_market_chart_png(
    model_display: str,
    series: AggregatedMarketSeries,
    *,
    region: str = "Россия",
    shop_min_rub: Optional[int] = None,
    shop_max_rub: Optional[int] = None,
) -> bytes:
    """Рендерит PNG-график динамики медианы и коридора q25-q75."""
    canvas = Image.new("RGBA", (CHART_WIDTH, CHART_HEIGHT), _BG)
    draw = ImageDraw.Draw(canvas)

    font_title = _load_font(28, bold=True)
    font_sub = _load_font(19, bold=False)
    font_sub_bold = _load_font(19, bold=True)
    font_axis = _load_font(16, bold=False)
    font_pill = _load_font(16, bold=True)
    font_legend = _load_font(15, bold=False)
    font_footer = _load_font(15, bold=False)

    period_label = CHART_PERIOD_LABELS.get(series.period, series.period)
    title_text = f"{model_display} · {period_label}"
    if region:
        title_text += f" · {region}"
    draw.text((48, 28), title_text, font=font_title, fill=_TEXT_MAIN)

    trend = series.trend
    if trend is not None:
        sub_x = 48
        sub_y = 68
        head = f"Медиана: {_rub(trend.latest_median_rub)}"
        draw.text((sub_x, sub_y), head, font=font_sub_bold, fill=_TEXT_MAIN)
        hw, _ = _text_size(draw, head, font_sub_bold)
        sub_x += hw + 14

        if trend.delta_window_rub is not None and trend.quoted_days >= 2:
            d = trend.delta_window_rub
            pct = trend.delta_window_pct
            sign = "+" if d > 0 else ("−" if d < 0 else "")
            pct_str = f" / {sign}{abs(int(round(pct)))}%" if pct is not None and d != 0 else ""
            if d == 0:
                delta_str = "без изменений"
                delta_color = _TEXT_MUTED
            else:
                delta_str = f"{sign}{_rub(abs(d))}{pct_str}"
                delta_color = _GREEN if d > 0 else _RED
            draw.text((sub_x, sub_y), delta_str, font=font_sub_bold, fill=delta_color)
            dw, _ = _text_size(draw, delta_str, font_sub_bold)
            sub_x += dw + 14

        meta = f"· {trend.quoted_days} дн. с данными"
        draw.text((sub_x, sub_y), meta, font=font_sub, fill=_TEXT_MUTED)

    # Legend on top right
    has_shop = (
        shop_min_rub is not None
        and shop_max_rub is not None
        and shop_min_rub > 0
        and shop_max_rub > 0
    )
    leg_items: list[tuple[str, str]] = [
        ("line", "Медиана"),
        ("band", "q25–q75"),
    ]
    if has_shop:
        leg_items.append(("shop", "Магазин"))

    leg_x = CHART_WIDTH - 48
    leg_y = 78
    for kind, label in reversed(leg_items):
        lw, lh = _text_size(draw, label, font_legend)
        leg_x -= lw
        draw.text((leg_x, leg_y - lh // 2), label, font=font_legend, fill=_TEXT_MUTED)
        leg_x -= 26
        if kind == "line":
            draw.line([(leg_x, leg_y), (leg_x + 18, leg_y)], fill=_LINE_BLUE, width=4)
        elif kind == "band":
            draw.rectangle([leg_x, leg_y - 6, leg_x + 18, leg_y + 6], fill=(147, 197, 253, 180))
        elif kind == "shop":
            _draw_dashed_line(
                draw,
                leg_x,
                leg_y,
                leg_x + 18,
                leg_y,
                fill=_SHOP_ORANGE,
                width=3,
                dash=6,
                gap=4,
            )
        leg_x -= 18

    plot_left = 104
    plot_right = CHART_WIDTH - 56
    plot_top = 122
    plot_bottom = 540
    plot_bounds = (plot_left + 4, plot_top + 4, plot_right - 4, plot_bottom - 4)

    draw.rounded_rectangle(
        [plot_left, plot_top, plot_right, plot_bottom],
        radius=10,
        fill=_PLOT_BG,
        outline=_BORDER,
        width=1,
    )

    points = series.points
    if not points:
        msg = "Нет подтверждённых котировок за выбранный период"
        mw, mh = _text_size(draw, msg, font_sub)
        draw.text(
            ((plot_left + plot_right - mw) / 2, (plot_top + plot_bottom - mh) / 2),
            msg,
            font=font_sub,
            fill=_TEXT_MUTED,
        )
        return _encode_png(canvas)

    y_values: list[int] = []
    for pt in points:
        y_values.extend([pt.q25_rub, pt.median_rub, pt.q75_rub])
    if has_shop and shop_min_rub is not None and shop_max_rub is not None:
        y_values.extend([int(shop_min_rub), int(shop_max_rub)])

    raw_min = min(y_values)
    raw_max = max(y_values)
    raw_span = max(1, raw_max - raw_min)
    pad = max(1_000.0, raw_span * 0.14)
    step = _nice_step(raw_span + pad * 2, target_ticks=5)
    y_min = max(0, int(math.floor((raw_min - pad) / step) * step))
    y_max = int(math.ceil((raw_max + pad) / step) * step)
    if y_max <= y_min:
        y_max = y_min + step

    def y_to_px(value: float) -> float:
        ratio = (value - y_min) / (y_max - y_min)
        return plot_bottom - ratio * (plot_bottom - plot_top)

    # Y grid + labels
    tick_val = y_min
    while tick_val <= y_max:
        py = y_to_px(tick_val)
        if plot_top - 1 <= py <= plot_bottom + 1:
            draw.line([(plot_left, py), (plot_right, py)], fill=_GRID, width=1)
            lbl = _rub_short(tick_val)
            lw, lh = _text_size(draw, lbl, font_axis)
            draw.text((plot_left - lw - 12, py - lh / 2 - 1), lbl, font=font_axis, fill=_TEXT_MUTED)
        tick_val += step

    inner_left = plot_left + 32
    inner_right = plot_right - 32
    xs = _compute_x_coords(points, inner_left, inner_right)

    # Overlay layer for semi-transparent fills (q25-q75 band + shop band)
    overlay = Image.new("RGBA", (CHART_WIDTH, CHART_HEIGHT), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    if has_shop and shop_min_rub is not None and shop_max_rub is not None:
        s_lo = min(int(shop_min_rub), int(shop_max_rub))
        s_hi = max(int(shop_min_rub), int(shop_max_rub))
        if s_hi > s_lo:
            odraw.rectangle(
                [plot_left + 1, y_to_px(s_hi), plot_right - 1, y_to_px(s_lo)],
                fill=_SHOP_BAND,
            )

    if len(points) >= 2:
        upper = [(xs[i], y_to_px(points[i].q75_rub)) for i in range(len(points))]
        lower = [(xs[i], y_to_px(points[i].q25_rub)) for i in range(len(points) - 1, -1, -1)]
        odraw.polygon(upper + lower, fill=_BAND_BLUE)
    else:
        x0 = xs[0]
        odraw.rounded_rectangle(
            [x0 - 16, y_to_px(points[0].q75_rub), x0 + 16, y_to_px(points[0].q25_rub)],
            radius=6,
            fill=_BAND_BLUE,
        )

    canvas = Image.alpha_composite(canvas, overlay)
    draw = ImageDraw.Draw(canvas)

    # Shop dashed line + badge
    occupied_rects: list[tuple[int, int, int, int]] = []
    if has_shop and shop_min_rub is not None and shop_max_rub is not None:
        s_lo = min(int(shop_min_rub), int(shop_max_rub))
        s_hi = max(int(shop_min_rub), int(shop_max_rub))
        shop_mid_y = y_to_px((s_lo + s_hi) / 2.0)
        _draw_dashed_line(
            draw,
            plot_left + 2,
            shop_mid_y,
            plot_right - 2,
            shop_mid_y,
            fill=_SHOP_ORANGE,
            width=2,
            dash=10,
            gap=7,
        )
        shop_lbl = (
            f"Магазин {_rub_short(s_lo)}"
            if s_lo == s_hi
            else f"Магазин {_rub_short(s_lo)}–{_rub_short(s_hi)}"
        )
        shop_rect = _draw_pill_label(
            draw,
            plot_right - 10,
            shop_mid_y - 18 if shop_mid_y - 34 > plot_top else shop_mid_y + 18,
            shop_lbl,
            font_axis,
            bg=(255, 247, 237, 240),
            fg=_SHOP_ORANGE,
            border=_SHOP_ORANGE,
            bounds=plot_bounds,
            align="right",
        )
        occupied_rects.append(shop_rect)

    # Median line segments
    for i in range(len(points) - 1):
        p1 = points[i]
        p2 = points[i + 1]
        x1, y1 = xs[i], y_to_px(p1.median_rub)
        x2, y2 = xs[i + 1], y_to_px(p2.median_rub)
        day_gap = (p2.start_date - p1.end_date).days
        is_gap = series.granularity == "day" and day_gap > 3
        if is_gap:
            _draw_dashed_line(
                draw,
                x1,
                y1,
                x2,
                y2,
                fill=_LINE_GAP,
                width=3,
                dash=8,
                gap=6,
            )
        else:
            draw.line([(x1, y1), (x2, y2)], fill=_LINE_BLUE, width=4)

    # Point markers
    if len(points) <= 45:
        radius = 6 if len(points) <= 20 else 4
        for i, pt in enumerate(points):
            cx = xs[i]
            cy = y_to_px(pt.median_rub)
            box = [cx - radius, cy - radius, cx + radius, cy + radius]
            if pt.quality == QUALITY_SOFT:
                draw.ellipse(box, fill=_WHITE, outline=_LINE_BLUE, width=2)
            else:
                draw.ellipse(box, fill=_LINE_BLUE, outline=_WHITE, width=2)

    # Highlight latest point
    last_idx = len(points) - 1
    last_pt = points[last_idx]
    lx = xs[last_idx]
    ly = y_to_px(last_pt.median_rub)
    draw.ellipse([lx - 7, ly - 7, lx + 7, ly + 7], fill=_LINE_BLUE, outline=_WHITE, width=3)

    falling_tail = (
        len(points) >= 2 and points[last_idx].median_rub < points[last_idx - 1].median_rub
    )
    if falling_tail and ly + 44 < plot_bottom:
        last_pill_y = ly + 28
    elif ly - 44 > plot_top:
        last_pill_y = ly - 28
    else:
        last_pill_y = ly + 28

    last_rect = _draw_pill_label(
        draw,
        lx + 8 if len(points) > 1 else lx,
        last_pill_y,
        _rub(last_pt.median_rub),
        font_pill,
        bg=_LINE_BLUE,
        fg=_WHITE,
        bounds=plot_bounds,
        align="right" if len(points) > 1 else "center",
    )
    occupied_rects.append(last_rect)

    # Annotate max & min if distinct from latest and non-overlapping
    if len(points) >= 3:
        max_idx = max(range(len(points)), key=lambda i: points[i].median_rub)
        min_idx = min(range(len(points)), key=lambda i: points[i].median_rub)
        for idx, is_max in ((max_idx, True), (min_idx, False)):
            if idx == last_idx:
                continue
            pt = points[idx]
            px = xs[idx]
            py = y_to_px(pt.median_rub)
            target_y = py - 24 if is_max else py + 24
            candidate_txt = f"{'Макс' if is_max else 'Мин'} {_rub_short(pt.median_rub)}"
            tw, th = _text_size(draw, candidate_txt, font_axis)
            bw, bh = tw + 20, th + 10
            left = max(plot_bounds[0], min(int(round(px - bw / 2)), plot_bounds[2] - bw))
            top = max(plot_bounds[1], min(int(round(target_y - bh / 2)), plot_bounds[3] - bh))
            cand_rect = (left, top, left + bw, top + bh)
            if any(_rects_overlap(cand_rect, used) for used in occupied_rects):
                continue
            rect = _draw_pill_label(
                draw,
                px,
                target_y,
                candidate_txt,
                font_axis,
                bg=_WHITE,
                fg=_TEXT_MAIN,
                border=_BORDER,
                bounds=plot_bounds,
                align="center",
            )
            occupied_rects.append(rect)

    # X axis ticks
    tick_indices = _pick_x_tick_indices(xs)
    for idx in tick_indices:
        px = xs[idx]
        lbl = points[idx].label
        draw.line([(px, plot_bottom), (px, plot_bottom + 6)], fill=_BORDER, width=1)
        lw, _ = _text_size(draw, lbl, font_axis)
        tx = max(plot_left, min(px - lw / 2, plot_right - lw))
        draw.text((tx, plot_bottom + 12), lbl, font=font_axis, fill=_TEXT_MUTED)

    # Footer
    gran_text = _GRANULARITY_RU.get(series.granularity, series.granularity)
    footer_left = f"Шкала: {gran_text}"
    if series.granularity == "day":
        footer_left += " · пунктир — пропуск > 3 дн · полая точка — мало объявлений"
    draw.text((48, CHART_HEIGHT - 36), footer_left, font=font_footer, fill=_TEXT_MUTED)

    if trend is not None:
        footer_right = f"Актуально на {trend.latest_date.strftime('%d.%m.%Y')}"
        rw, _ = _text_size(draw, footer_right, font_footer)
        draw.text((CHART_WIDTH - 48 - rw, CHART_HEIGHT - 36), footer_right, font=font_footer, fill=_TEXT_MUTED)

    return _encode_png(canvas)


def _encode_png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()
