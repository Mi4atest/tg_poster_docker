"""Расчёт «цены без скидки» для ценников."""
from __future__ import annotations

from typing import Any

MIN_STRIKE_MARKUP_PERCENT = 1
MAX_STRIKE_MARKUP_PERCENT = 100
DEFAULT_STRIKE_MARKUP_PERCENT = 5
PRESET_STRIKE_MARKUP_PERCENTS = (5, 10, 15)


def normalize_strike_markup_percent(raw: Any) -> int:
    """Привести процент наценки к целому в допустимом диапазоне; иначе дефолт."""
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_STRIKE_MARKUP_PERCENT
    if v < MIN_STRIKE_MARKUP_PERCENT or v > MAX_STRIKE_MARKUP_PERCENT:
        return DEFAULT_STRIKE_MARKUP_PERCENT
    return v


def calc_strike_price(cash_rub: int, markup_percent: int) -> int:
    """Цена без скидки: базовая + markup%, округление вверх до 100₽."""
    if cash_rub <= 0:
        return 0
    pct = normalize_strike_markup_percent(markup_percent)
    # Целая арифметика: избегаем float (напр. 10000*1.12 → 11200.000000000002).
    numerator = cash_rub * (100 + pct)
    return ((numerator + 9999) // 10000) * 100


def format_price_tag_amount(rub: int) -> str:
    """Формат цены на ценнике: пробелы между тысячами."""
    if rub <= 0:
        return "0"
    s = f"{rub:,}".replace(",", " ")
    return s
