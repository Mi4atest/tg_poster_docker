"""Тесты парсера ссылок и шаблона прайса VK-канала."""
from app.utils.vk_channel_link import (
    parse_vk_channel_message_link,
    parse_vk_channel_message_links,
)
from app.utils.vk_channel_price_template import (
    DEFAULT_CANONICAL_PRICE,
    parse_price_list_template,
)


def test_parse_vk_channel_link_url():
    ref = parse_vk_channel_message_link(
        "https://vk.ru/im/channels/-235526445?cmid=1"
    )
    assert ref is not None
    assert ref.peer_id == -235526445
    assert ref.cmid == 1


def test_parse_vk_channel_link_bare():
    ref = parse_vk_channel_message_link("-235526445, 1")
    assert ref is not None
    assert ref.peer_id == -235526445
    assert ref.cmid == 1


def test_parse_vk_channel_links_multi():
    refs = parse_vk_channel_message_links(
        "https://vk.ru/im/channels/-235526445?cmid=1\n"
        "https://vk.ru/im/channels/-235526445?cmid=2"
    )
    assert len(refs) == 2
    assert refs[0].cmid == 1
    assert refs[1].cmid == 2


def test_parse_canonical_template_sections():
    tpl = parse_price_list_template(DEFAULT_CANONICAL_PRICE)
    assert len(tpl.sections) == 10
    assert len(tpl.all_slots()) == 103
    ids = [s.id for s in tpl.sections]
    assert ids[0] == "airpods"
    assert ids[-1] == "iphone_new"
    iphone = tpl.sections[-1]
    assert iphone.slots[0].model == "14"
    assert iphone.slots[0].color == "⚫️"
    assert iphone.slots[0].storage == "1+1"


def test_formatter_empty_fits_limit():
    from app.utils.vk_channel_price_formatter import (
        SAFE_MESSAGE_BUDGET,
        build_vk_channel_price,
        build_telegram_channel_price,
    )
    from app.utils.vk_channel_price_template import parse_price_list_template, DEFAULT_CANONICAL_PRICE

    tpl = parse_price_list_template(DEFAULT_CANONICAL_PRICE)
    rendered = build_vk_channel_price(
        template=tpl,
        products=[],
        with_links=False,
        split_if_needed=True,
    )
    assert rendered.stats["char_len"] <= SAFE_MESSAGE_BUDGET
    assert len(rendered.parts) == 1
    assert "AirPods 4" in rendered.text

    tg = build_telegram_channel_price(
        template=tpl,
        products=[],
        with_links=False,
        max_len=4000,
        max_parts=4,
    )
    assert len(tg.parts) >= 1
    assert len(tg.parts) <= 4
    assert all(len(p) <= 4000 for p in tg.parts)
    assert "AirPods 4" in tg.parts[0] or any("AirPods 4" in p for p in tg.parts)


VK_MANUAL_PRICE = """
🍏Актуальный прайс новой техники Apple на 20.12.2026🍏

● — в наличии, ○ — на заказ (1–4 дня)

🎧 AirPods
● AirPods 4 — 9900₽
● AirPods 5 — 12400₽
○ AirPods 5 WCC — 14500₽

✏ Apple Pencil
● Pencil Pro — 10500₽

🗺 AirTag
● AirTag — 3500₽
● AirTag (4 шт.) — 9500₽

⌚ Apple Watch SE
○ SE2 40 мм, Midnight — 18500₽
● SE3 44 мм, Starlight — 24500₽

⌚ Apple Watch 11
○ 42 мм, Space Gray — от 29500₽

⌚ Apple Watch 12
● 42 мм, Black — 32500₽
○ 42 мм, Dark Bronze (olive) — 32900₽
● 46 мм, Light Gold — 37500₽

📋 iPad
● iPad 11 (A16, 2025) 128GB, Blue — 42500₽

📋 iPad Air
● iPad Air 11" M4 (2026) 128GB Wi-Fi, Blue — 62900₽

💻 MacBook
● MacBook Neo 8/256 — 63500₽

🔄 iPhone (обменки)
● iPhone 17 256GB eSim — 69900₽
● iPhone Air 256GB eSim — 69500₽

📱 iPhone (новые)

iPhone 17
○ 256GB ⚫ eSim — 75500₽
● 256GB ⚪ Sim+eSim — 76500₽

iPhone 18 Pro
● 256GB ⚫ eSim — 113500₽
● 256GB 🔴 Sim+eSim — 120500₽

iPhone Duo
○ 256GB ⚫ eSim —
○ 512GB ⚪ eSim —

Указанные цены являются ознакомительными.
——————————————————————————————
🍏 Гарантия 14 дней
📱 Подписывайся:
🛒 Авито: vk.cc/cM9uve
"""


def test_parse_vk_manual_price_sections_and_colors():
    tpl = parse_price_list_template(VK_MANUAL_PRICE)
    ids = [s.id for s in tpl.sections]
    assert ids == [
        "airpods",
        "pencil",
        "airtag",
        "watch_se",
        "watch_11",
        "watch_12",
        "ipad",
        "ipad_air",
        "macbook",
        "tradein",
        "iphone_new",
    ]
    by_id = {s.id: s for s in tpl.sections}
    assert [slot.label for slot in by_id["pencil"].slots] == ["Pencil Pro"]
    assert [slot.model for slot in by_id["watch_12"].slots] == ["AW 12", "AW 12", "AW 12"]
    assert by_id["watch_12"].slots[0].color == "⚫️"
    assert by_id["watch_12"].slots[1].color == "🟤"
    assert by_id["watch_12"].slots[2].color == "🟡"
    assert by_id["macbook"].slots[0].category == "macbook"
    iphone = by_id["iphone_new"]
    subgroups = [slot.subgroup_title for slot in iphone.slots]
    assert "iPhone 18 Pro" in subgroups
    assert "iPhone Duo" in subgroups
    duo = [slot for slot in iphone.slots if slot.subgroup_title == "iPhone Duo"]
    assert duo[0].model == "Duo"
    assert duo[0].color == "⚫️"
    assert duo[0].storage == "esim"
    seventeen = [slot for slot in iphone.slots if slot.subgroup_title == "iPhone 17"]
    assert seventeen[0].color == "⚫️"
    assert seventeen[1].color == "⚪️"
    assert by_id["pencil"].slots[0].fallback_price == 10500
    assert by_id["pencil"].slots[0].fallback_in_stock is True
    assert by_id["watch_11"].slots[0].fallback_ot is True
    assert by_id["watch_11"].slots[0].fallback_price == 29500
    assert all(s.title != "📱 Подписывайся:" for s in tpl.sections)


def test_template_fallback_keeps_price_without_db_product():
    from app.utils.vk_channel_price_formatter import build_telegram_channel_price

    tpl = parse_price_list_template(VK_MANUAL_PRICE)
    rendered = build_telegram_channel_price(
        template=tpl,
        products=[],
        with_links=False,
        max_len=4000,
        max_parts=4,
    )
    text = rendered.text
    assert "Pencil Pro — 10500₽" in text
    assert "AirTag — 3500₽" in text
    assert "MacBook Neo 8/256 — 63500₽" in text
    assert "от 29500₽" in text
    assert "● Pencil Pro" in text or "● Pencil Pro —" in text
    assert "Подписывайся" not in text
    assert "Watch 12" in text or "Apple Watch 12" in text
