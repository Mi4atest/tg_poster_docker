"""Тесты клавиатуры настроек ценников: пресеты и свой процент."""
from app.bot.keyboards.settings_keyboard import get_settings_price_tags_keyboard


def _button_texts(markup) -> list[str]:
    return [btn.text for row in markup.inline_keyboard for btn in row]


def _button_callbacks(markup) -> list[str]:
    return [btn.callback_data for row in markup.inline_keyboard for btn in row]


def test_price_tags_keyboard_presets_and_custom():
    kb = get_settings_price_tags_keyboard(5)
    texts = _button_texts(kb)
    callbacks = _button_callbacks(kb)
    assert "✅ +5%" in texts
    assert "+10%" in texts
    assert "+15%" in texts
    assert "✏️ Свой %" in texts
    assert "settings_price_tags_pct_5" in callbacks
    assert "settings_price_tags_pct_10" in callbacks
    assert "settings_price_tags_pct_15" in callbacks
    assert "settings_price_tags_pct_custom" in callbacks


def test_price_tags_keyboard_marks_custom_percent():
    kb = get_settings_price_tags_keyboard(12)
    texts = _button_texts(kb)
    assert "+5%" in texts
    assert "+10%" in texts
    assert "+15%" in texts
    assert "✅ +12% (свой)" in texts
    assert "✅ +5%" not in texts
