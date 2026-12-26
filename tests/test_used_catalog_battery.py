"""Процент АКБ в каталоге б/у: парсер, формат строки, тумблер."""
from datetime import datetime, timezone

from app.bot.keyboards.settings_keyboard import get_settings_reports_keyboard
from app.bot.utils.product_list_formatter import format_full_products_list
from app.bot.utils.used_products_channel_updater import _format_product_line as tg_line
from app.bot.utils.used_products_max_channel_updater import (
    _build_full_text,
    _format_product_line as max_line,
)
from app.utils.used_catalog_battery import (
    format_used_catalog_list_name,
    parse_catalog_battery_percent,
)


def test_parse_battery_from_typical_posts():
    assert parse_catalog_battery_percent("🔋Аккумулятор: 89%") == 89
    assert parse_catalog_battery_percent("🔋 Аккумулятор: 100% (3 цикла)") == 100
    assert parse_catalog_battery_percent("Аккумулятор: 84% (заменена)") == 84
    assert parse_catalog_battery_percent("🔋Аккумулятор: 90% (заменена)") == 90


def test_parse_battery_skips_missing_and_card_markup():
    text = (
        "📅 Не активирован\n"
        "🍏 Наличными. Картой, QR +15%\n"
        "📱 IMEI 356770698943063 (3063)"
    )
    assert parse_catalog_battery_percent(text) is None
    assert parse_catalog_battery_percent("") is None
    assert parse_catalog_battery_percent("Аккумулятор: 140%") is None


def test_format_name_appends_percent_only_when_enabled():
    product = {
        "name": "iPhone 16 Pro 128Gb Desert Titanium 6719",
        "battery_percent": 89,
    }
    assert format_used_catalog_list_name(product, show_battery_percent=False) == "16 Pro 128Gb 🟡 6719"
    assert format_used_catalog_list_name(product, show_battery_percent=True) == "16 Pro 128Gb 🟡 6719 89%"


def test_format_name_keeps_line_when_percent_missing():
    product = {"name": "iPhone Air 256Gb Light Gold 3063"}
    assert format_used_catalog_list_name(product, show_battery_percent=True) == "Air 256Gb 🟡 3063"


def test_format_name_reads_percent_from_post_text():
    product = {
        "name": "iPhone 11 Pro 512Gb Silver 8185",
        "post_text": "🔋Аккумулятор: 100% (заменена)",
    }
    assert format_used_catalog_list_name(product, show_battery_percent=True) == "11 Pro 512Gb ⚪️ 8185 100%"


def test_full_list_includes_battery_when_enabled():
    products = [
        {
            "id": 1,
            "name": "iPhone 16 Pro 128Gb Desert Titanium 6719",
            "price": "56500₽",
            "battery_percent": 89,
            "telegram_link": "https://t.me/AppleShop43/1",
            "vk_product_link": "https://vk.ru/market-1_2",
        }
    ]
    text_on = format_full_products_list(products, show_battery_percent=True)
    text_off = format_full_products_list(products, show_battery_percent=False)
    assert "6719 89%" in text_on
    assert "6719 89%" not in text_off
    assert "6719</a>" in text_off


def test_telegram_and_max_lines_include_battery(monkeypatch):
    monkeypatch.setattr(
        "app.utils.used_catalog_battery.is_used_catalog_battery_percent_enabled",
        lambda: True,
    )
    product = {
        "name": "iPhone 16 Pro 128Gb Desert Titanium 6719",
        "price": "56500₽",
        "battery_percent": 89,
        "telegram_link": "https://t.me/AppleShop43/1",
        "max_list_href": "https://max.ru/c/-1/abc",
        "vk_product_link": "https://vk.ru/market-1_2",
    }
    assert "6719 89%" in tg_line(product)
    assert "6719 89%" in max_line(product)


def test_max_catalog_novelties_include_battery(monkeypatch):
    monkeypatch.setattr(
        "app.utils.used_catalog_battery.is_used_catalog_battery_percent_enabled",
        lambda: True,
    )
    now = datetime.now(timezone.utc)
    products = [
        {
            "id": 1,
            "name": "iPhone 15 128Gb Black 1111",
            "price": "50000₽",
            "battery_percent": 86,
            "max_list_href": "https://max.ru/c/-1/abc",
            "published_max_at": now,
        }
    ]
    text = _build_full_text(products)
    assert "1111 86%" in text


def test_reports_keyboard_has_battery_toggle():
    on_kb = get_settings_reports_keyboard(battery_percent_enabled=True)
    off_kb = get_settings_reports_keyboard(battery_percent_enabled=False)
    on_texts = [btn.text for row in on_kb.inline_keyboard for btn in row]
    off_texts = [btn.text for row in off_kb.inline_keyboard for btn in row]
    callbacks = [btn.callback_data for row in on_kb.inline_keyboard for btn in row]
    assert "🟢 АКБ % в каталоге б/у" in on_texts
    assert "🔴 АКБ % в каталоге б/у" in off_texts
    assert "settings_toggle_used_catalog_battery" in callbacks
