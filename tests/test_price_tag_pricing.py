"""Тесты расчёта «цены без скидки» для ценников."""
from app.utils.price_tag_pricing import (
    PRESET_STRIKE_MARKUP_PERCENTS,
    calc_strike_price,
    format_price_tag_amount,
    normalize_strike_markup_percent,
)


def test_calc_strike_price_5_percent_rounds_up_to_100():
    assert calc_strike_price(43500, 5) == 45700  # 45675 → 45700
    assert calc_strike_price(10000, 5) == 10500
    assert calc_strike_price(10001, 5) == 10600


def test_calc_strike_price_10_percent():
    assert calc_strike_price(43500, 10) == 47900
    assert calc_strike_price(10000, 10) == 11000


def test_calc_strike_price_15_percent():
    assert calc_strike_price(10000, 15) == 11500
    assert calc_strike_price(43500, 15) == 50100  # 50025 → 50100


def test_calc_strike_price_custom_percent():
    assert calc_strike_price(10000, 7) == 10700
    assert calc_strike_price(10000, 12) == 11200


def test_calc_strike_price_invalid_percent_defaults_to_5():
    assert calc_strike_price(10000, 0) == 10500
    assert calc_strike_price(10000, -3) == 10500
    assert calc_strike_price(10000, 101) == 10500


def test_calc_strike_price_zero():
    assert calc_strike_price(0, 5) == 0


def test_format_price_tag_amount():
    assert format_price_tag_amount(43500) == "43 500"
    assert format_price_tag_amount(900) == "900"


def test_normalize_strike_markup_percent():
    assert normalize_strike_markup_percent(15) == 15
    assert normalize_strike_markup_percent("12") == 12
    assert normalize_strike_markup_percent(None) == 5
    assert normalize_strike_markup_percent("abc") == 5
    assert normalize_strike_markup_percent(0) == 5
    assert normalize_strike_markup_percent(100) == 100
    assert normalize_strike_markup_percent(101) == 5


def test_preset_strike_markup_percents_include_15():
    assert PRESET_STRIKE_MARKUP_PERCENTS == (5, 10, 15)
