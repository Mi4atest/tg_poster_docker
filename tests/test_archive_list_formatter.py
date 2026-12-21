"""Компактный список архива постов: имена, страница, лимит Telegram."""

from app.bot.utils.archive_list_formatter import (
    ARCHIVE_DAY_PER_PAGE,
    TELEGRAM_MESSAGE_LIMIT,
    archive_nav_row,
    archive_post_button_label,
    clamp_archive_page,
    compact_archive_post_name,
    day_page_callback,
    format_archive_day_html,
    format_archive_today_html,
    telegram_utf16_len,
    today_page_callback,
)
from app.utils.time_msk import msk_day_bounds_naive_utc
from datetime import date, datetime, timezone


def _post(i: int, *, hour: int = 12) -> dict:
    return {
        "id": f"p{i}",
        "name": f"🔥iPhone 14 Pro 256Gb Silver {1000 + i} (Б/у, Оригинал)🔥 [{20122000 + i}]",
        "created_at": f"2026-12-20T{hour:02d}:59:00",
        "photos": [1, 2, 3, 4, 5, 6],
        "videos": [1],
        "is_published_vk": True,
        "is_published_telegram": True,
        "is_published_instagram": True,
        "is_published_max": True,
        "is_published_avito": False,
    }


def test_compact_archive_post_name_strips_noise():
    name = compact_archive_post_name(
        "🔥iPhone 14 Pro 256Gb Silver 1769 (Б/у, Оригинал)🔥 [20122002]"
    )
    assert name == "14 Pro 256Gb Silver 1769"
    assert compact_archive_post_name(
        "🔥iPhone 15 128Gb Blue 9426 (Б/у, Оригинал)🔥 💵Цена: [20122013]"
    ) == "15 128Gb Blue 9426"
    assert compact_archive_post_name(
        "🔥iPhone 14 Pro 256Gb Space Black 9715 (Б/у, [15122113]"
    ) == "14 Pro 256Gb Space Black 9715"
    assert compact_archive_post_name(
        "🔥Apple Watch Ultra 2, 49mm Black Titanium (1226047) [15121919]"
    ) == "Apple Watch Ultra 2, 49mm Black Titanium (1226047)"


def test_day_html_uses_custom_emoji_and_msk_time():
    html = format_archive_day_html([_post(1, hour=12)], day=20, month=12, year=2026)
    assert "📁 <b>20 декабря 2026</b> · 1" in html
    assert "<b>1. 15:59</b>  14 Pro 256Gb Silver 1001" in html
    assert "<blockquote>" not in html
    assert '<tg-emoji emoji-id="5463375215725671627">🙊</tg-emoji>' in html
    assert '<tg-emoji emoji-id="5426990524831642021">💬</tg-emoji>' in html
    assert '<tg-emoji emoji-id="5348533850429470257">🌐</tg-emoji>' in html
    assert '<tg-emoji emoji-id="5361632749063013291">📡</tg-emoji>' in html
    assert '<tg-emoji emoji-id="5314707757453029689">🛍</tg-emoji>' not in html
    assert "✅" not in html
    assert "❌" not in html
    assert "ВК" not in html
    assert "Авито" not in html
    assert "Опубликован:" not in html


def test_day_html_paginates_and_stays_under_telegram_limit():
    posts = [_post(i) for i in range(30)]
    page0 = format_archive_day_html(posts, day=15, month=12, year=2026, page=0)
    page1 = format_archive_day_html(posts, day=15, month=12, year=2026, page=1)
    assert "стр. 1/4" in page0
    assert "<b>1. " in page0
    assert "<b>8. " in page0
    assert "<b>9. " not in page0
    assert "стр. 2/4" in page1
    assert "<b>9. " in page1
    assert telegram_utf16_len(page0) <= TELEGRAM_MESSAGE_LIMIT
    assert telegram_utf16_len(page1) <= TELEGRAM_MESSAGE_LIMIT


def test_today_html_and_nav_callbacks():
    posts = [_post(i) for i in range(10)]
    html = format_archive_today_html(posts, today_label="21.12.2026", page=0)
    assert "Сегодня (21.12.2026)</b> · 10" in html
    assert "стр. 1/2" in html
    nav = archive_nav_row(
        page=0,
        total_items=10,
        prev_cb=today_page_callback(-1),
        next_cb=today_page_callback(1),
    )
    assert nav == [("Вперед ➡️", "archive_today_1")]
    assert today_page_callback(0) == "archive_root"
    assert day_page_callback(2026, 12, 15, 0) == "archive_day_2026_12_15"
    assert day_page_callback(2026, 12, 15, 2) == "archive_day_2026_12_15_2"
    assert clamp_archive_page(9, 10) == 1
    label = archive_post_button_label(posts[0], 1)
    assert label.startswith("1. ")
    assert len(label) <= 64
    assert ARCHIVE_DAY_PER_PAGE == 8


def test_plain_emoji_fallback_has_no_custom_tags():
    html = format_archive_day_html(
        [_post(1)], day=20, month=12, year=2026, custom_emoji=False
    )
    assert "<tg-emoji" not in html
    assert "✅" not in html
    assert "🅥" in html
    assert "🛒" not in html


def test_msk_day_bounds_cross_utc_midnight():
    start, end = msk_day_bounds_naive_utc(date(2026, 12, 16))
    # 16.12 00:00 МСК = 15.12 21:00 UTC
    assert start == datetime(2026, 12, 15, 21, 0, tzinfo=timezone.utc).replace(tzinfo=None)
    assert end == datetime(2026, 12, 16, 21, 0, tzinfo=timezone.utc).replace(tzinfo=None)
