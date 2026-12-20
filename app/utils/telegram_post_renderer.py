"""Сборка текста поста Telegram-канала из актуальной цены и статуса товара."""
from __future__ import annotations

import hashlib
import re
from typing import Optional

UNAVAILABLE_MARKERS = ("#неактуально", "\\#неактуально")


def strip_unavailable_mark(text: str) -> str:
    raw = text or ""
    stripped = raw.lstrip()
    for marker in UNAVAILABLE_MARKERS:
        if stripped.startswith(marker):
            stripped = stripped[len(marker) :].lstrip("\n").strip()
            return stripped
    return raw


def apply_unavailable_mark(text: str, unavailable: bool) -> str:
    body = strip_unavailable_mark(text or "")
    if unavailable:
        return f"#неактуально\n\n{body}" if body else "#неактуально"
    return body


def format_price_for_post(price: Optional[str]) -> Optional[str]:
    if not price:
        return None
    clean = re.sub(r"[^\d.,]", "", str(price)).replace(",", ".").replace(" ", "")
    if not clean:
        return None
    try:
        value = float(clean)
        return f"{int(value):,}".replace(",", " ")
    except (TypeError, ValueError):
        return clean


def apply_price_to_text(text: str, price: Optional[str]) -> str:
    """Подставить текущую цену товара в исходный текст поста."""
    formatted = format_price_for_post(price)
    if not formatted:
        return text or ""
    source = text or ""
    patterns = [
        (r"(Цена:?\s*)(\d+[\s\.,]?\d*)\s*(?:₽|руб|р\.?|RUB)", f"Цена: {formatted}₽"),
        (r"(\d+[\s\.,]?\d*)\s*(?:₽|руб|р\.?|RUB)", f"{formatted}₽"),
    ]
    for pattern, replacement in patterns:
        if re.search(pattern, source, re.IGNORECASE):
            return re.sub(pattern, replacement, source, count=1, flags=re.IGNORECASE)
    return source


def render_product_source_text(
    post_text: str,
    *,
    price: Optional[str],
    status: Optional[str],
) -> str:
    """Исходный текст поста с актуальной ценой и пометкой статуса."""
    with_price = apply_price_to_text(post_text or "", price)
    unavailable = (status or "").strip().lower() == "unavailable"
    return apply_unavailable_mark(with_price, unavailable)


def text_checksum(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def extract_message_id(telegram_link: Optional[str]) -> Optional[int]:
    if not telegram_link:
        return None
    match = re.search(r"/(\d+)$", str(telegram_link).strip())
    if not match:
        return None
    try:
        return int(match.group(1))
    except (TypeError, ValueError):
        return None
