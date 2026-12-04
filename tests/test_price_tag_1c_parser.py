"""Тесты парсера сырых ценников 1С, совместимости с product_parser и защиты черновиков."""

from app.bot.keyboards.main_keyboard import get_post_actions_keyboard, post_actions_kb_for_user
from app.bot.keyboards.post_1c_keyboard import format_1c_preview_message, get_1c_preview_keyboard
from app.utils.price_tag_1c_parser import (
    ConditionFlags,
    DEFAULT_1C_FOOTER,
    draft_has_media,
    looks_like_1c_price_tag,
    parse_1c_raw_text,
    render_1c_post,
    split_drafts_by_media,
)
from app.utils.product_parser import parse_product_data


RAW_IPHONE_17_PM = (
    "Сотовый телефон бу iPhone 17 Pro Max 512Gb Cosmic Orange 1136 100%  \n"
    "  \n"
    "  \n"
    "Товар бывший в употреблении, оригинал, комплект: полный, АКБ 100% (139 циклов), "
    "без RuStore, активирован 28.06.2026, гарантия 14 дней, imei 355579664891136  \n"
    "  \n"
    "99\u00A0900 руб."
)


def test_looks_like_1c_price_tag_positive():
    assert looks_like_1c_price_tag(RAW_IPHONE_17_PM) is True
    assert looks_like_1c_price_tag(
        "Сотовый телефон бу iPhone 16 Pro 256Gb White Titanium 6179 91%\n"
        "Товар бывший в употреблении, оригинал, комплект: телефон и з/у, АКБ 91%, "
        "без RuStore, гарантия 14 дней, imei 351817726076179\n"
        "61 900 руб."
    ) is True


def test_looks_like_1c_price_tag_negative_for_formatted_and_regular_posts():
    rendered = render_1c_post(
        parse_1c_raw_text(RAW_IPHONE_17_PM),
        conditions=ConditionFlags(excellent=True),
        footer=DEFAULT_1C_FOOTER,
    )
    assert looks_like_1c_price_tag(rendered) is False
    assert looks_like_1c_price_tag("Скидка на все чехлы -20% до конца недели!") is False
    assert looks_like_1c_price_tag("Продам iPhone 15 за 55 000 руб.") is False
    assert looks_like_1c_price_tag("") is False


def test_iphone_17_pro_max_matches_expected_template_and_capitalizes_activation():
    item = parse_1c_raw_text(RAW_IPHONE_17_PM)
    result = render_1c_post(
        item,
        conditions=ConditionFlags(excellent=True),
        footer=DEFAULT_1C_FOOTER,
    )

    expected = (
        "🔥iPhone 17 Pro Max 512Gb Cosmic Orange 1136 (Б/у, Оригинал)🔥\n\n"
        "💵Цена: 99900р.\n\n"
        "📅Активирован 28.06.2026\n"
        "🧾Телефон оригинальный, без признаков ремонта\n"
        "✨Отличное внешнее состояние\n"
        "📦Комплект: коробка и кабель (📦➰)\n"
        "🔋Аккумулятор: 100% (139 циклов)\n"
        "📱IMEI 355579664891136 (1136)\n\n"
        f"——————————————\n{DEFAULT_1C_FOOTER}"
    )
    assert result == expected


def test_iphone_phone_and_charger_kit():
    raw = (
        "Сотовый телефон бу iPhone 16 Pro 256Gb White Titanium 6179 91%\n"
        "Товар бывший в употреблении, оригинал, комплект: телефон и з/у, АКБ 91%, "
        "без RuStore, гарантия 14 дней, imei 351817726076179\n"
        "61 900 руб."
    )
    rendered = render_1c_post(parse_1c_raw_text(raw), conditions=ConditionFlags(good=True), footer="")
    assert "🔥iPhone 16 Pro 256Gb White Titanium 6179 (Б/у, Оригинал)🔥" in rendered
    assert "💵Цена: 61900р." in rendered
    assert "👍Хорошее внешнее состояние" in rendered
    assert "📦Комплект: телефон и кабель (📱➰)" in rendered
    assert "🔋Аккумулятор: 91%" in rendered
    assert "📱IMEI 351817726076179 (6179)" in rendered
    assert "——————————————" not in rendered


def test_apple_watch_obmenka_hides_repair_line_and_uses_sn():
    raw = (
        "Умные часы бу Apple Watch Ultra 2 49mm Titanium (4412) 100%\n"
        "Товар бывший в употреблении, оригинал, комплект: часы и з/у, "
        "АКБ 100%, s/n: G99ABCD1234\n"
        "52 500 руб."
    )
    rendered = render_1c_post(
        parse_1c_raw_text(raw),
        conditions=ConditionFlags(not_activated=True, new_condition=True),
        footer="📍Наш магазин",
    )
    assert "🔥Apple Watch Ultra 2 49mm Titanium (4412) (Б/у, Оригинал)🔥" in rendered
    assert "🧾" not in rendered
    assert "📅Не активирован" in rendered
    assert "🆕Состояние новых часов" in rendered
    assert "📦Комплект: часы и зарядное устройство (⌚🔌)" in rendered
    assert "⌚S/N: G99ABCD1234" in rendered
    assert "——————————————\n📍Наш магазин" in rendered


def test_triggers_defects_and_replaced_components_normalization():
    raw = (
        "Сотовый телефон бу iPhone 15 Pro 128Gb Natural Titanium 8821 88%\n"
        "Товар бывший в употреблении, оригинал, чек первой покупки от 01.02.2024, "
        "только eSim, царапина на корпусе, тачскрин заменен, АКБ менялся, разъем новый, "
        "комплект: телефон, АКБ 88%, imei: 350000000008821\n"
        "58 000 руб."
    )
    rendered = render_1c_post(parse_1c_raw_text(raw), conditions=ConditionFlags(), footer="")
    assert "🧾Чек первой покупки от 01.02.2024" in rendered
    assert "⚠️Поддерживает только eSim" in rendered
    assert "⚠️царапина на корпусе" in rendered
    assert "🧾Телефон оригинальный, менялся аккумулятор, дисплей, разъём" in rendered
    assert "📦Комплект: телефон (📱)" in rendered


def test_other_devices_fallback_title():
    raw_ipad = (
        "Планшет бу iPad Air 5 64Gb Space Gray 9123 95%\n"
        "Товар бывший в употреблении, оригинал, комплект: полный, АКБ 95%, гарантия 14 дней\n"
        "39 900 руб."
    )
    assert looks_like_1c_price_tag(raw_ipad) is True
    rendered = render_1c_post(parse_1c_raw_text(raw_ipad), conditions=ConditionFlags(excellent=True), footer="")
    assert "🔥iPad Air 5 64Gb Space Gray 9123 (Б/у, Оригинал)🔥" in rendered
    assert "💵Цена: 39900р." in rendered
    assert "🧾Оригинальное устройство, без признаков ремонта" in rendered


def test_rendered_post_compatible_with_product_parser():
    rendered = render_1c_post(
        parse_1c_raw_text(RAW_IPHONE_17_PM),
        conditions=ConditionFlags(excellent=True),
        footer=DEFAULT_1C_FOOTER,
    )
    parsed = parse_product_data(rendered)
    assert parsed["name"] == "iPhone 17 Pro Max 512Gb Cosmic Orange 1136"
    assert parsed["price"] and "99900" in parsed["price"]
    assert parsed["description"] and "IMEI 355579664891136" in parsed["description"]


def test_split_drafts_by_media_protects_queue():
    drafts = [
        {"id": "1", "photos": ["p1"], "videos": []},
        {"id": "2", "photos": [], "videos": []},
        {"id": "3", "photos": [], "videos": ["v1"]},
        {"id": "4", "photos": None, "videos": None},
    ]
    ready, awaiting = split_drafts_by_media(drafts)
    assert [d["id"] for d in ready] == ["1", "3"]
    assert [d["id"] for d in awaiting] == ["2", "4"]
    assert draft_has_media(drafts[0]) is True
    assert draft_has_media(drafts[1]) is False


def test_post_actions_keyboard_shows_quick_add_media_only_for_empty_draft():
    kb_empty_draft = post_actions_kb_for_user(
        {"in_archive": False},
        post={"id": "1", "photos": [], "videos": []},
    )
    assert kb_empty_draft.inline_keyboard[0][0].callback_data == "quick_add_media"

    kb_ready_draft = post_actions_kb_for_user(
        {"in_archive": False},
        post={"id": "2", "photos": ["p1"], "videos": []},
    )
    assert kb_ready_draft.inline_keyboard[0][0].callback_data == "publish_all"

    kb_archive = get_post_actions_keyboard(from_archive=True, needs_media=True)
    assert kb_archive.inline_keyboard[0][0].callback_data == "publish_all"


def test_1c_preview_keyboard_and_message():
    cond = ConditionFlags(excellent=True)
    kb = get_1c_preview_keyboard(cond, avito_enabled=True, avito_screen_level=1, avito_body_level=2)
    callbacks = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert "pc1c_toggle_excellent" in callbacks
    assert "pc1c_avito_cycle_scr" in callbacks
    assert "pc1c_save_draft_next" in callbacks
    assert "pc1c_add_photos_now" in callbacks
    assert "pc1c_use_raw" in callbacks

    msg = format_1c_preview_message("🔥Тест🔥", avito_enabled=True, avito_screen_level=1, avito_body_level=2)
    assert "Распознан ценник 1С" in msg
    assert "Авито:" in msg
