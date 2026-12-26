"""Процент АКБ для строк каталога б/у."""
from __future__ import annotations

import re
from typing import Any, Mapping, Optional

from app.utils.product_formatter import format_product_name_for_list

# Берём именно строку «Аккумулятор: NN%», чтобы не цеплять «Картой, QR +15%».
_CATALOG_BATTERY_RE = re.compile(
    r"(?:🔋\s*)?аккумулятор\s*:\s*(\d{1,3})\s*%",
    re.IGNORECASE,
)


def parse_catalog_battery_percent(post_text: str) -> Optional[int]:
    """Достаёт процент АКБ из текста поста. Нет строки — None."""
    text = post_text or ""
    match = _CATALOG_BATTERY_RE.search(text)
    if not match:
        return None
    try:
        value = int(match.group(1))
    except (TypeError, ValueError):
        return None
    if 0 <= value <= 100:
        return value
    return None


def battery_percent_from_product(product: Mapping[str, Any]) -> Optional[int]:
    raw = product.get("battery_percent")
    if raw is not None and raw != "":
        try:
            value = int(raw)
        except (TypeError, ValueError):
            value = None
        else:
            if 0 <= value <= 100:
                return value
    return parse_catalog_battery_percent(str(product.get("post_text") or ""))


def is_used_catalog_battery_percent_enabled() -> bool:
    try:
        from app.services.settings_service import get_settings_service

        return bool(get_settings_service().is_used_catalog_battery_percent_enabled())
    except Exception:
        return False


def format_used_catalog_list_name(
    product: Mapping[str, Any],
    *,
    show_battery_percent: Optional[bool] = None,
) -> str:
    """Короткое имя для каталога; при включённой настройке добавляет «89%»."""
    name = format_product_name_for_list(str(product.get("name") or "Без названия"))
    enabled = (
        is_used_catalog_battery_percent_enabled()
        if show_battery_percent is None
        else bool(show_battery_percent)
    )
    if not enabled:
        return name
    percent = battery_percent_from_product(product)
    if percent is None:
        return name
    return f"{name} {percent}%"
