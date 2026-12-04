"""Тесты парсера полного прайса и моста в пакетное обновление цен."""
from app.utils.bulk_price_matcher import MatchStatus, match_full_price_list
from app.utils.bulk_price_parser import parse_label
from app.utils.price_list_engine import (
    compare_price_lists,
    format_channel_diff_messages,
    format_diff_line,
    parse_prices,
)

OLD_PRICE_LIST = """
APPLE 

🎧 AirPods
• AirPods 4 — 9500₽
• AirPods 4 ANC — 10900₽
• AirPods 5 —11900₽
• AirPods 5 WCC — 14300₽
• AirPods Pro 3 — 18700₽
• AirPods Max 2 —

✏️ Apple Pencil
• Pencil Pro — 10500₽

🗺️ AirTag
• AirTag — 3500₽
• AirTag (4 шт.) — 9500₽

⌚ Apple Watch SE

• SE2 40 мм, Midnight — 18900₽
• SE2 44 мм, Midnight — 19900₽

• SE3 40 мм, Midnight — 20500₽
• SE3 40 мм, Starlight — 21900₽
• SE3 44 мм, Midnight — 22900₽
• SE3 44 мм, Starlight — 24900₽

⌚ Apple Watch 11
• 42 мм, Space Gray — запрос
• 46 мм, Space Gray — 30900₽

⌚ Apple Watch 12
• 42 мм, Black — 35500₽
• 42 мм, Space Gray — 35000₽
• 42 мм, Light Gold — 35900₽
• 42 мм, Dark Bronze (olive) — 35900₽
• 46 мм, Black — 39500₽
• 46 мм, Space Gray — 38900₽
• 46 мм, Light Gold — 39500₽
• 46 мм, Dark Bronze (olive) — 39500₽ 

📋 iPad
• iPad 11 (A16, 2025) 128GB, Blue — 39900₽
• iPad 11 (A16, 2025) 128GB, White — 40900₽
• iPad 11 (A16, 2025) 128GB, Pink — 40900₽
• iPad 11 (A16, 2025) 128GB, Yellow — 39900₽

📋 iPad Air
• iPad Air 11" M4 (2026) 128GB Wi-Fi, Blue — 63900₽
• iPad Air 11" M4 (2026) 128GB Wi-Fi, Starlight — 63900₽
• iPad Air 11" M4 (2026) 128GB Wi-Fi, Purple — 63900₽
• iPad Air 11" M4 (2026) 128GB Wi-Fi, Gray — 63900₽

MacBook Neo 8/256 - 64900₽ 

🔄 iPhone (обменки)
• iPhone 17 256GB eSim — 69900
• iPhone 17 256GB — 71500
• iPhone 17 512GB eSim — 76500
• iPhone 17 512GB — 79900
• iPhone 17 Pro 256GB eSim — 88500
• iPhone 17 Pro 512GB eSim - 98900
• iPhone 17 Pro Max 256GB eSim — 
• iPhone AIR 256GB eSim — 69500
• iPhone AIR 512GB eSim — 74900

📱 iPhone (новые)

iPhone 14 Sim+eSim
• 128GB — 🔵 46500₽

iPhone 17e
• 256GB ⚫️ eSim — 
• 256GB ⚪️ eSim — 
• 256GB 🌸 eSim — 
• 256GB ⚫️ Sim+eSim — 64500₽
• 256GB ⚪️ Sim+eSim — 59500₽
• 256GB 🌸 Sim+eSim — 58500₽

iPhone 17
• 256GB ⚫️ eSim — 75500
• 256GB ⚪️ eSim — 75500
• 256GB 🔵 eSim — 75500
• 256GB 🟢 eSim — 74500
• 256GB 🟣 eSim — 75000
• 256GB ⚫️ Sim+eSim — 75900₽
• 256GB ⚪️ Sim+eSim — 75900₽
• 256GB 🔵 Sim+eSim — 75900₽
• 256GB 🟢 Sim+eSim — 75900₽
• 256GB 🟣 Sim+eSim — 75900₽

iPhone Air
• 256GB ⚫️ eSim — 76900₽
• 256GB ⚪️ eSim — 76500₽
• 256GB 🟡 eSim — 75900₽
• 256GB 🔵 eSim — 75900₽

iPhone 17 Pro
• 256GB ⚪️ eSim — 97500₽
• 256GB 🔵 eSim — 96900₽
• 256GB 🟠 eSim — 96900₽
• 256GB ⚪️ Sim+eSim — 106500₽
• 256GB 🔵 Sim+eSim — 101000₽
• 256GB 🟠 Sim+eSim — 97500₽

iPhone 17 Pro Max
• 256GB ⚪️ eSim — 103900₽
• 256GB 🔵 eSim — 97500₽
• 256GB 🟠 eSim — 97900₽
• 256GB ⚪️ Sim+eSim — 114500₽
• 256GB 🔵 Sim+eSim — 108500₽
• 256GB 🟠 Sim+eSim — 107500₽

iPhone 18 Pro
• 256GB ⚫️ eSim — 109000₽
• 256GB ⚪️ eSim — 108500₽
• 256GB 🔵 eSim — 110000₽
• 256GB 🔴 eSim — 111500₽
• 256GB ⚫️ Sim+eSim — 122000₽
• 256GB ⚪️ Sim+eSim — 120000₽
• 256GB 🔵 Sim+eSim — 120500₽
• 256GB 🔴 Sim+eSim — 122500₽
• 512GB ⚫️ eSim — 129000₽
• 512GB ⚪️ eSim — 137000₽
• 512GB 🔵 eSim — 129000₽
• 512GB 🔴 eSim — 128500₽
• 512GB ⚫️ Sim+eSim — 140000₽
• 512GB ⚪️ Sim+eSim — 148500₽
• 512GB 🔵 Sim+eSim — 142000₽
• 512GB 🔴 Sim+eSim — 143500₽

iPhone 18 Pro Max 
• 256GB ⚫️ eSim — 121500₽
• 256GB ⚪️ eSim — 121000₽
• 256GB 🔵 eSim — 123000₽
• 256GB 🔴 eSim — 121500₽
• 256GB ⚫️ Sim+eSim — 128500₽
• 256GB ⚪️ Sim+eSim — 128500₽
• 256GB 🔵 Sim+eSim — 132500₽
• 256GB 🔴 Sim+eSim — 134500₽
• 512GB ⚫️ eSim — 141500₽
• 512GB ⚪️ eSim — 144500₽
• 512GB 🔵 eSim — 141500₽
• 512GB 🔴 eSim — 141500₽
• 512GB ⚫️ Sim+eSim — 146000₽
• 512GB ⚪️ Sim+eSim — 152000₽
• 512GB 🔵 Sim+eSim — 153000₽
• 512GB 🔴 Sim+eSim — 155000₽

IPhone Duo 
• 256GB Night Sky eSim 212000
• 256GB Star White eSim 212000

• 512GB Night Sky eSim 230000
• 512GB Star White eSim 230000
"""

NEW_PRICE_LIST = """
APPLE 

🎧 AirPods
• AirPods 4 — 9500₽
• AirPods 4 ANC — 10900₽
• AirPods 5 —11900₽
• AirPods 5 WCC — 14300₽
• AirPods Pro 3 — 18700₽
• AirPods Max 2 —

✏️ Apple Pencil
• Pencil Pro — 10500₽

🗺️ AirTag
• AirTag — 3500₽
• AirTag (4 шт.) — 9500₽

⌚ Apple Watch SE

• SE2 40 мм, Midnight — 18900₽
• SE2 44 мм, Midnight — 19900₽

• SE3 40 мм, Midnight — 20500₽
• SE3 40 мм, Starlight — 21900₽
• SE3 44 мм, Midnight — 22900₽
• SE3 44 мм, Starlight — 24900₽

⌚ Apple Watch 11
• 42 мм, Space Gray — запрос
• 46 мм, Space Gray — 30900₽

⌚ Apple Watch 12
• 42 мм, Black — 35500₽
• 42 мм, Space Gray — 35000₽
• 42 мм, Light Gold — 35900₽
• 42 мм, Dark Bronze (olive) — 35900₽
• 46 мм, Black — 39500₽
• 46 мм, Space Gray — 38900₽
• 46 мм, Light Gold — 39500₽
• 46 мм, Dark Bronze (olive) — 39500₽ 

📋 iPad
• iPad 11 (A16, 2025) 128GB, Blue — 39900₽
• iPad 11 (A16, 2025) 128GB, White — 40900₽
• iPad 11 (A16, 2025) 128GB, Pink — 40900₽
• iPad 11 (A16, 2025) 128GB, Yellow — 39900₽

📋 iPad Air
• iPad Air 11" M4 (2026) 128GB Wi-Fi, Blue — 63900₽
• iPad Air 11" M4 (2026) 128GB Wi-Fi, Starlight — 63900₽
• iPad Air 11" M4 (2026) 128GB Wi-Fi, Purple — 63900₽
• iPad Air 11" M4 (2026) 128GB Wi-Fi, Gray — 63900₽

MacBook Neo 8/256 - 64900₽ 

🔄 iPhone (обменки)
• iPhone 17 256GB eSim — 69900
• iPhone 17 256GB — 71900
• iPhone 17 512GB eSim — 76500
• iPhone 17 512GB — 79900
• iPhone 17 Pro 256GB eSim — 88500
• iPhone 17 Pro 512GB eSim - 98900
• iPhone 17 Pro Max 256GB eSim — 
• iPhone AIR 256GB eSim — 69500
• iPhone AIR 512GB eSim — 74900

📱 iPhone (новые)

iPhone 14 Sim+eSim
• 128GB — 🔵 46500₽

iPhone 17e
• 256GB ⚫️ eSim — 
• 256GB ⚪️ eSim — 
• 256GB 🌸 eSim — 
• 256GB ⚫️ Sim+eSim — 64500₽
• 256GB ⚪️ Sim+eSim — 59500₽
• 256GB 🌸 Sim+eSim — 58500₽

iPhone 17
• 256GB ⚫️ eSim — 75500
• 256GB ⚪️ eSim — 75500
• 256GB 🔵 eSim — 75500
• 256GB 🟢 eSim — 74500
• 256GB 🟣 eSim — 75000
• 256GB ⚫️ Sim+eSim — 76500₽
• 256GB ⚪️ Sim+eSim — 76900₽
• 256GB 🔵 Sim+eSim — 76500₽
• 256GB 🟢 Sim+eSim — 76500₽
• 256GB 🟣 Sim+eSim — 76900₽

iPhone Air
• 256GB ⚫️ eSim — 77500₽
• 256GB ⚪️ eSim — 77500₽
• 256GB 🟡 eSim — 76900₽
• 256GB 🔵 eSim — 76900₽

iPhone 17 Pro
• 256GB ⚪️ eSim — 100500₽
• 256GB 🔵 eSim — 97500₽
• 256GB 🟠 eSim — 95900₽
• 256GB ⚪️ Sim+eSim — 107500₽
• 256GB 🔵 Sim+eSim — 103500₽
• 256GB 🟠 Sim+eSim — 99500₽

iPhone 17 Pro Max
• 256GB ⚪️ eSim — 107500₽
• 256GB 🔵 eSim — 99500₽
• 256GB 🟠 eSim — 97900₽
• 256GB ⚪️ Sim+eSim — 115500₽
• 256GB 🔵 Sim+eSim — 110000₽
• 256GB 🟠 Sim+eSim — 107500₽

iPhone 18 Pro
• 256GB ⚫️ eSim — 112500₽
• 256GB ⚪️ eSim — 110500₽
• 256GB 🔵 eSim — 112500₽
• 256GB 🔴 eSim — 116500₽
• 256GB ⚫️ Sim+eSim — 123000₽
• 256GB ⚪️ Sim+eSim — 121000₽
• 256GB 🔵 Sim+eSim — 121500₽
• 256GB 🔴 Sim+eSim — 123500₽
• 512GB ⚫️ eSim — 131000₽
• 512GB ⚪️ eSim — 135500₽
• 512GB 🔵 eSim — 131000₽
• 512GB 🔴 eSim — 131000₽
• 512GB ⚫️ Sim+eSim — 141500₽
• 512GB ⚪️ Sim+eSim — 147500₽
• 512GB 🔵 Sim+eSim — 144000₽
• 512GB 🔴 Sim+eSim — 144000₽

iPhone 18 Pro Max 
• 256GB ⚫️ eSim — 122000₽
• 256GB ⚪️ eSim — 122000₽
• 256GB 🔵 eSim — 123500₽
• 256GB 🔴 eSim — 124000₽
• 256GB ⚫️ Sim+eSim — 130500₽
• 256GB ⚪️ Sim+eSim — 130500₽
• 256GB 🔵 Sim+eSim — 135000₽
• 256GB 🔴 Sim+eSim — 136500₽
• 512GB ⚫️ eSim — 142000₽
• 512GB ⚪️ eSim — 146500₽
• 512GB 🔵 eSim — 142000₽
• 512GB 🔴 eSim — 142000₽
• 512GB ⚫️ Sim+eSim — 148500₽
• 512GB ⚪️ Sim+eSim — 153000₽
• 512GB 🔵 Sim+eSim — 156000₽
• 512GB 🔴 Sim+eSim — 157500₽

IPhone Duo 
• 256GB Night Sky eSim 204000
• 256GB Star White eSim 200000

• 512GB Night Sky eSim 230000
• 512GB Star White eSim 225000
"""

EXPECTED_DIFF_LINES = [
    "17 256GB (обменка): 71500 → 71900 (+400₽)",
    "17 256GB ⚫️ Sim+eSim: 75900 → 76500 (+600₽)",
    "17 256GB ⚪️ Sim+eSim: 75900 → 76900 (+1000₽)",
    "17 256GB 🔵 Sim+eSim: 75900 → 76500 (+600₽)",
    "17 256GB 🟢 Sim+eSim: 75900 → 76500 (+600₽)",
    "17 256GB 🟣 Sim+eSim: 75900 → 76900 (+1000₽)",
    "Air 256GB ⚫️ eSim: 76900 → 77500 (+600₽)",
    "Air 256GB ⚪️ eSim: 76500 → 77500 (+1000₽)",
    "Air 256GB 🟡 eSim: 75900 → 76900 (+1000₽)",
    "Air 256GB 🔵 eSim: 75900 → 76900 (+1000₽)",
    "17 Pro 256GB ⚪️ eSim: 97500 → 100500 (+3000₽)",
    "17 Pro 256GB 🔵 eSim: 96900 → 97500 (+600₽)",
    "17 Pro 256GB 🟠 eSim: 96900 → 95900 (-1000₽)",
    "17 Pro 256GB ⚪️ Sim+eSim: 106500 → 107500 (+1000₽)",
    "17 Pro 256GB 🔵 Sim+eSim: 101000 → 103500 (+2500₽)",
    "17 Pro 256GB 🟠 Sim+eSim: 97500 → 99500 (+2000₽)",
    "17 Pro Max 256GB ⚪️ eSim: 103900 → 107500 (+3600₽)",
    "17 Pro Max 256GB 🔵 eSim: 97500 → 99500 (+2000₽)",
    "17 Pro Max 256GB ⚪️ Sim+eSim: 114500 → 115500 (+1000₽)",
    "17 Pro Max 256GB 🔵 Sim+eSim: 108500 → 110000 (+1500₽)",
    "18 Pro 256GB ⚫️ eSim: 109000 → 112500 (+3500₽)",
    "18 Pro 256GB ⚪️ eSim: 108500 → 110500 (+2000₽)",
    "18 Pro 256GB 🔵 eSim: 110000 → 112500 (+2500₽)",
    "18 Pro 256GB 🔴 eSim: 111500 → 116500 (+5000₽)",
    "18 Pro 256GB ⚫️ Sim+eSim: 122000 → 123000 (+1000₽)",
    "18 Pro 256GB ⚪️ Sim+eSim: 120000 → 121000 (+1000₽)",
    "18 Pro 256GB 🔵 Sim+eSim: 120500 → 121500 (+1000₽)",
    "18 Pro 256GB 🔴 Sim+eSim: 122500 → 123500 (+1000₽)",
    "18 Pro 512GB ⚫️ eSim: 129000 → 131000 (+2000₽)",
    "18 Pro 512GB ⚪️ eSim: 137000 → 135500 (-1500₽)",
    "18 Pro 512GB 🔵 eSim: 129000 → 131000 (+2000₽)",
    "18 Pro 512GB 🔴 eSim: 128500 → 131000 (+2500₽)",
    "18 Pro 512GB ⚫️ Sim+eSim: 140000 → 141500 (+1500₽)",
    "18 Pro 512GB ⚪️ Sim+eSim: 148500 → 147500 (-1000₽)",
    "18 Pro 512GB 🔵 Sim+eSim: 142000 → 144000 (+2000₽)",
    "18 Pro 512GB 🔴 Sim+eSim: 143500 → 144000 (+500₽)",
    "18 Pro Max 256GB ⚫️ eSim: 121500 → 122000 (+500₽)",
    "18 Pro Max 256GB ⚪️ eSim: 121000 → 122000 (+1000₽)",
    "18 Pro Max 256GB 🔵 eSim: 123000 → 123500 (+500₽)",
    "18 Pro Max 256GB 🔴 eSim: 121500 → 124000 (+2500₽)",
    "18 Pro Max 256GB ⚫️ Sim+eSim: 128500 → 130500 (+2000₽)",
    "18 Pro Max 256GB ⚪️ Sim+eSim: 128500 → 130500 (+2000₽)",
    "18 Pro Max 256GB 🔵 Sim+eSim: 132500 → 135000 (+2500₽)",
    "18 Pro Max 256GB 🔴 Sim+eSim: 134500 → 136500 (+2000₽)",
    "18 Pro Max 512GB ⚫️ eSim: 141500 → 142000 (+500₽)",
    "18 Pro Max 512GB ⚪️ eSim: 144500 → 146500 (+2000₽)",
    "18 Pro Max 512GB 🔵 eSim: 141500 → 142000 (+500₽)",
    "18 Pro Max 512GB 🔴 eSim: 141500 → 142000 (+500₽)",
    "18 Pro Max 512GB ⚫️ Sim+eSim: 146000 → 148500 (+2500₽)",
    "18 Pro Max 512GB ⚪️ Sim+eSim: 152000 → 153000 (+1000₽)",
    "18 Pro Max 512GB 🔵 Sim+eSim: 153000 → 156000 (+3000₽)",
    "18 Pro Max 512GB 🔴 Sim+eSim: 155000 → 157500 (+2500₽)",
    "256GB Night Sky eSim: 212000 → 204000 (-8000₽)",
    "256GB Star White eSim: 212000 → 200000 (-12000₽)",
    "512GB Star White eSim: 230000 → 225000 (-5000₽)",
]


def test_compare_real_price_lists_matches_user_report():
    diff = compare_price_lists(OLD_PRICE_LIST, NEW_PRICE_LIST)
    actual_lines = [format_diff_line(c.name, c.old_price, c.new_price) for c in diff.changes]
    assert actual_lines == EXPECTED_DIFF_LINES
    assert diff.added == []
    assert diff.removed == []


def test_parse_hierarchy_display_names_compatible_with_parse_label():
    parsed = parse_prices(NEW_PRICE_LIST)
    by_display = {item.display_name: item for item in parsed.items}

    ip17 = by_display["17 256GB ⚫️ Sim+eSim"]
    assert ip17.price == 76500
    lbl = parse_label(ip17.display_name)
    assert lbl.category == "iphone"
    assert lbl.model == "17"
    assert lbl.memory == "256"
    assert lbl.color == "⚫️"
    assert lbl.storage == "1+1"

    watch12 = by_display["12 42 мм, Dark Bronze (olive)"]
    assert watch12.price == 35900
    w_lbl = parse_label(watch12.display_name)
    assert w_lbl.category == "watch"
    assert w_lbl.model == "AW 12"
    assert w_lbl.size == "42mm"
    assert w_lbl.color == "🟤"


def test_tradein_marked_and_not_applied():
    parsed = parse_prices(NEW_PRICE_LIST)
    tradein_items = [p for p in parsed.items if p.condition == "tradein"]
    assert len(tradein_items) == 9
    assert any(p.display_name == "17 256GB (обменка)" and p.price == 71900 for p in tradein_items)

    catalog = [
        {
            "id": 1,
            "name": "iPhone 17 256Gb Black Sim+eSim",
            "display_label": None,
            "price": "75900₽",
            "collection_name": "iPhone новые",
            "custom_button_id": None,
        },
        {
            "id": 2,
            "name": "iPhone 17 256Gb Black eSim",
            "display_label": None,
            "price": "75500₽",
            "collection_name": "iPhone новые",
            "custom_button_id": None,
        },
    ]
    report = match_full_price_list(
        """
🔄 iPhone (обменки)
• iPhone 17 256GB eSim — 69900
• iPhone 17 256GB — 71900

📱 iPhone (новые)
iPhone 17
• 256GB ⚫️ eSim — 75500
• 256GB ⚫️ Sim+eSim — 76500₽
""",
        catalog,
    )
    assert report.skipped_non_catalog_count == 2
    assert report.unchanged_count == 1
    assert len(report.results) == 1
    assert report.results[0].status == MatchStatus.MATCHED
    assert report.results[0].product_id == 1
    assert report.results[0].line.old_rub == 75900
    assert report.results[0].line.new_rub == 76500


def test_duo_and_empty_prices_and_request_and_macbook():
    parsed = parse_prices(NEW_PRICE_LIST)
    by_display = {item.display_name: item for item in parsed.items}

    assert by_display["256GB Night Sky eSim"].price == 204000
    assert by_display["256GB Star White eSim"].price == 200000
    assert by_display["512GB Star White eSim"].price == 225000

    # Пустые цены и «запрос» дают price=None
    assert by_display["AirPods Max 2"].price is None
    assert by_display["11 42 мм, Space Gray — запрос"].price is None
    assert by_display["17e 256GB ⚫️ eSim"].price is None

    # MacBook не приклеивается к предыдущей секции iPad
    mb = by_display["MacBook Neo 8/256"]
    assert mb.category == "macbook"
    assert mb.price == 64900


def test_match_full_price_list_against_db_and_channel_diff():
    catalog = [
        {
            "id": 10,
            "name": "iPhone 14 128Gb Blue Sim+eSim",
            "display_label": None,
            "price": "46500₽",
            "collection_name": "iPhone новые",
            "custom_button_id": None,
        },
        {
            "id": 11,
            "name": "iPhone 17 256Gb Black Sim+eSim",
            "display_label": None,
            "price": "75900₽",
            "collection_name": "iPhone новые",
            "custom_button_id": None,
        },
        {
            "id": 12,
            "name": "iPhone 17 Pro 256Gb Cosmic Orange eSim",
            "display_label": None,
            "price": "96900₽",
            "collection_name": "iPhone новые",
            "custom_button_id": None,
        },
        {
            "id": 13,
            "name": "Apple AirPods 5",
            "display_label": None,
            "price": "11900₽",
            "collection_name": "Airpods",
            "custom_button_id": None,
        },
        {
            "id": 14,
            "name": "Apple Watch 12 42mm Black",
            "display_label": None,
            "price": "35500₽",
            "collection_name": "custom",
            "custom_button_id": 102,
        },
    ]

    snippet = """
🎧 AirPods
• AirPods 5 —11900₽
• AirPods Max 2 —

✏️ Apple Pencil
• Pencil Pro — 10500₽

⌚ Apple Watch 11
• 42 мм, Space Gray — запрос

⌚ Apple Watch 12
• 42 мм, Black — 35500₽

MacBook Neo 8/256 - 64900₽

📱 iPhone (новые)
iPhone 14 Sim+eSim
• 128GB — 🔵 46500₽

iPhone 17
• 256GB ⚫️ Sim+eSim — 76500₽

iPhone 17 Pro
• 256GB 🟠 eSim — 95900₽
"""
    report = match_full_price_list(snippet, catalog)

    # 7 строк с ценой: AirPods 5, Pencil Pro, Watch 12 Black, MacBook, iPhone 14, iPhone 17, iPhone 17 Pro
    assert report.total_priced == 7
    assert report.skipped_non_catalog_count == 2  # Pencil Pro, MacBook
    assert report.unchanged_count == 3  # AirPods 5, Watch 12 Black, iPhone 14
    assert len(report.results) == 2
    assert all(r.status == MatchStatus.MATCHED for r in report.results)

    msgs = format_channel_diff_messages(
        [(r.display_label, r.line.old_rub, r.line.new_rub) for r in report.results]
    )
    assert len(msgs) == 1
    assert "17 256GB ⚫️ Sim+eSim: 75900 → 76500 (+600₽)" in msgs[0]
    assert "17 Pro 256GB 🟠 eSim: 96900 → 95900 (-1000₽)" in msgs[0]
    assert "<pre>" in msgs[0] and "</pre>" in msgs[0]
