"""Парсер и форматтер сырых описаний с ценников 1С для быстрого создания постов."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

MIN_PRICE = 1_000
MAX_PRICE = 1_000_000

DEFAULT_1C_FOOTER = (
    "🍏Гарантия 14 дней\n"
    "🍏Перенос всех данных\n"
    "🍏Кредит от 10 банков\n"
    "🍏Наличными. Картой, QR +10%\n"
    "🍏Доставка по запросу\n"
    "🍏Trade-In на Apple\n"
    "——————————————\n"
    "📍Мы находимся по адресу:\n"
    "Г. Киров, ул. Горького, 5А, ТРЦ «Джем Сити», 1 этаж («торговый остров» рядом с Palmoda).\n"
    "⏰ Работаем без выходных:\n"
    "с 10.00 до 22.00."
)

# Регулярные выражения для эвристики и парсинга
_RE_PRICE_RUB = re.compile(
    r"(?:^|\s)(\d{1,3}(?:[\s\u00A0]\d{3})+|\d{4,7})\s*руб\.?",
    re.IGNORECASE,
)
_RE_APPLE_TITLE = re.compile(
    r"(iPhone|Apple\s+Watch).+?(\d{4}|\(\d+\))",
    re.IGNORECASE,
)
_RE_PREFIX_STRIP = re.compile(
    r"^(?:сотовый\s+телефон|мобильный\s+телефон|смартфон|умные\s+часы|часы|"
    r"планшет|ноутбук|наушники|игровая\s+приставка|приставка|колонка|телефон|"
    r"устройство|товар)\s*(?:б/?у\s*)?",
    re.IGNORECASE,
)
_RE_TRAILING_BU_OR_PCT = re.compile(
    r"(?:\bб/?у\b|\d{2,3}%)",
    re.IGNORECASE,
)

_RE_ACTIVATION = re.compile(
    r"(?:не\s+)?актив[а-яё]*\s*\d{2}\.\d{2}\.\d{4}",
    re.IGNORECASE,
)
_RE_RECEIPT = re.compile(
    r"чек\s+п[её]р[внм][а-яё]*\s+п[ао]купки[^,\n]*",
    re.IGNORECASE,
)
_RE_SIM = re.compile(
    r"(?:поддерж[а-яё]*\s*)?(\d+)?\s*(?:[а-яё]+\s*)?(eSim|Sim)\b|только\s*(eSim)",
    re.IGNORECASE,
)
_RE_DEFECTS = re.compile(
    r"(?:пятно|скол|царапина|трещина|засвет|непрокрас)\s+на\s+"
    r"(?:камере|дисплее|корпусе|экране)",
    re.IGNORECASE,
)
_RE_BATTERY_REPLACED = re.compile(
    r"АКБ.*?(?:замен[еёа]?[нн]?[аыо]?[йя]?|менял[аои]?)",
    re.IGNORECASE,
)
_RE_REPLACED_COMPONENTS = re.compile(
    r"(дисплей|корпус|камера|крышка|аккумулятор|акум|акб|динамик|микрофон|"
    r"кнопк[аи]|разъём|разъем|тачскрин|тач|шлейф|плата)\s*"
    r"(?:замен[еёаяенныый]+|менял[аисься]+|новый)",
    re.IGNORECASE,
)
_RE_BATTERY = re.compile(
    r"АКБ\s+(\d{2,3})%\s*(?:\(([^)]+)\))?",
    re.IGNORECASE,
)
_RE_IMEI = re.compile(r"imei\s*:?\s*(\d{15})", re.IGNORECASE)
_RE_SN = re.compile(r"s/n\s*:?\s*([A-Za-z0-9]+)", re.IGNORECASE)

_RE_PHONE_HINTS = re.compile(
    r"iPhone|сотовый\s+телефон|смартфон|samsung|galaxy|xiaomi|redmi|poco|"
    r"pixel|honor|huawei|realme|oneplus|vivo|oppo|nothing\s+phone",
    re.IGNORECASE,
)
_RE_WATCH_HINTS = re.compile(r"Apple\s+Watch|умные\s+часы|smart\s*watch", re.IGNORECASE)


@dataclass(frozen=True)
class ConditionFlags:
    """Выбранные пользователем опции состояния на экране предпросмотра."""

    excellent: bool = False
    good: bool = False
    not_activated: bool = False
    new_condition: bool = False

    def to_dict(self) -> Dict[str, bool]:
        return {
            "excellent": self.excellent,
            "good": self.good,
            "not_activated": self.not_activated,
            "new_condition": self.new_condition,
        }

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, bool]]) -> "ConditionFlags":
        d = data or {}
        return cls(
            excellent=bool(d.get("excellent", False)),
            good=bool(d.get("good", False)),
            not_activated=bool(d.get("not_activated", False)),
            new_condition=bool(d.get("new_condition", False)),
        )


@dataclass(frozen=True)
class Parsed1CItem:
    """Разобранные поля сырого ценника из 1С."""

    raw_text: str
    cleaned_text: str
    title: Optional[str] = None
    price: Optional[int] = None
    device_kind: str = "phone"  # "phone" | "watch" | "other"
    triggers: List[str] = field(default_factory=list)
    replaced_components: List[str] = field(default_factory=list)
    kit_line: str = ""
    battery_line: str = ""
    device_id_line: str = ""


def clean_input_text(raw: str) -> str:
    """Удалить неразрывные пробелы, лишние пробелы и переносы строк."""
    if not raw:
        return ""
    return re.sub(r"\s+", " ", raw.replace("\u00A0", " ")).strip()


def looks_like_1c_price_tag(text: str) -> bool:
    """Определить, похож ли текст на сырой ценник, скопированный из 1С.

    Уже отформатированные посты (с эмодзи шаблона) всегда отклоняются.
    """
    if not text or not text.strip():
        return False

    # Уже готовый отформатированный пост — не трогаем.
    if "💵" in text and re.search(r"цена\s*:", text, re.IGNORECASE):
        return False
    formatted_markers = sum(
        1
        for marker in ("💵", "🧾", "📦Комплект:", "🔋Аккумулятор:", "📱IMEI", "————————")
        if marker in text
    )
    if formatted_markers >= 2:
        return False

    cleaned = clean_input_text(text)
    score = 0

    if _RE_PRICE_RUB.search(cleaned):
        score += 1
    if re.search(r"товар\s+бывший\s+в\s+употреблении", cleaned, re.IGNORECASE):
        score += 2
    if re.search(r"комплект\s*:", cleaned, re.IGNORECASE):
        score += 1
    if _RE_BATTERY.search(cleaned):
        score += 1
    if _RE_IMEI.search(cleaned) or _RE_SN.search(cleaned):
        score += 1
    if re.search(r"без\s+rustore", cleaned, re.IGNORECASE):
        score += 1
    if re.search(r"гарантия\s+\d+\s+дн", cleaned, re.IGNORECASE):
        score += 1
    if re.search(
        r"сотовый\s+телефон|умные\s+часы|смартфон\s+б/?у|планшет\s+б/?у|"
        r"ноутбук\s+б/?у|наушники\s+б/?у",
        cleaned,
        re.IGNORECASE,
    ):
        score += 1

    return score >= 2


def _detect_device_kind(cleaned: str) -> str:
    if _RE_WATCH_HINTS.search(cleaned):
        return "watch"
    if _RE_PHONE_HINTS.search(cleaned):
        return "phone"
    return "other"


def _extract_title(cleaned: str, raw: str) -> Optional[str]:
    # 1. Приоритетно — точный шаблон iPhone / Apple Watch как в старом анализаторе.
    match = _RE_APPLE_TITLE.search(cleaned)
    if match:
        title = _RE_TRAILING_BU_OR_PCT.sub("", match.group(0))
        title = re.sub(r"\s+", " ", title).strip()
        if title:
            return title

    # 2. Fallback для других товаров (iPad, MacBook, AirPods, Android и т.д.):
    #    в ценнике 1С название товара всегда идёт первой непустой строкой.
    for line in (raw or "").splitlines():
        candidate = clean_input_text(line)
        if not candidate:
            continue
        # Пропускаем, если первая строка сразу оказалась ценой или описанием
        if _RE_PRICE_RUB.fullmatch(candidate):
            continue
        if re.match(r"товар\s+бывший\s+в\s+употреблении", candidate, re.IGNORECASE):
            continue
        candidate = _RE_PREFIX_STRIP.sub("", candidate).strip()
        candidate = _RE_TRAILING_BU_OR_PCT.sub("", candidate)
        candidate = re.sub(r"\s+", " ", candidate).strip(" ,.-")
        if candidate:
            return candidate
        break

    return None


def _extract_price(cleaned: str) -> Optional[int]:
    match = _RE_PRICE_RUB.search(cleaned)
    if not match:
        return None
    digits = re.sub(r"[\s\u00A0]", "", match.group(1))
    try:
        price_number = int(digits)
    except ValueError:
        return None
    if MIN_PRICE <= price_number <= MAX_PRICE:
        return price_number
    return None


def _capitalize_first(text: str) -> str:
    text = text.strip()
    if not text:
        return text
    return text[0].upper() + text[1:]


def _extract_triggers(cleaned: str) -> List[str]:
    matches: List[str] = []

    for m in _RE_ACTIVATION.finditer(cleaned):
        val = re.sub(r"\s+", " ", m.group(0)).strip()
        matches.append(f"📅{_capitalize_first(val)}")

    for m in _RE_RECEIPT.finditer(cleaned):
        val = re.sub(r"\s+", " ", m.group(0)).strip()
        matches.append(f"🧾{_capitalize_first(val)}")

    for m in _RE_SIM.finditer(cleaned):
        only_esim = m.group(3)
        sim_kind = m.group(2)
        count_str = m.group(1)
        if only_esim or (sim_kind and sim_kind.lower() == "esim" and not count_str):
            matches.append("⚠️Поддерживает только eSim")
        elif count_str:
            word = "физическая Sim" if count_str == "1" else "физические Sim"
            matches.append(f"⚠️{count_str} {word}")

    for m in _RE_DEFECTS.finditer(cleaned):
        val = re.sub(r"\s+", " ", m.group(0)).strip()
        matches.append(f"⚠️{val}")

    # Дедупликация с сохранением порядка
    unique: List[str] = []
    for item in matches:
        if item not in unique:
            unique.append(item)
    return unique


def _extract_replaced_components(cleaned: str) -> List[str]:
    replaced: List[str] = []

    if _RE_BATTERY_REPLACED.search(cleaned):
        replaced.append("аккумулятор")

    for m in _RE_REPLACED_COMPONENTS.finditer(cleaned):
        raw_comp = m.group(1).lower()
        if any(k in raw_comp for k in ("дисплей", "тачскрин", "тач")):
            norm = "дисплей"
        elif any(k in raw_comp for k in ("аккумулятор", "акум", "акб")):
            norm = "аккумулятор"
        elif "разъ" in raw_comp or "разь" in raw_comp or "разем" in raw_comp:
            norm = "разъём"
        elif "кнопк" in raw_comp:
            norm = "кнопки"
        else:
            norm = raw_comp

        if norm not in replaced:
            replaced.append(norm)

    return replaced


def _extract_kit_line(cleaned: str, device_kind: str) -> str:
    is_watch = device_kind == "watch"

    if re.search(r"комплект\s*:\s*полный", cleaned, re.IGNORECASE):
        if is_watch:
            return "📦Комплект: коробка и зарядное устройство (📦🔌)"
        return "📦Комплект: коробка и кабель (📦➰)"

    if is_watch and re.search(r"часы\s+и\s+з[/\\]?у", cleaned, re.IGNORECASE):
        return "📦Комплект: часы и зарядное устройство (⌚🔌)"

    if not is_watch and re.search(r"телефон\s+и\s+з[/\\]?у", cleaned, re.IGNORECASE):
        return "📦Комплект: телефон и кабель (📱➰)"

    if is_watch:
        return "📦Комплект: часы (⌚)"
    if device_kind == "phone":
        return "📦Комплект: телефон (📱)"
    return "📦Комплект: устройство"


def _extract_battery_line(cleaned: str) -> str:
    match = _RE_BATTERY.search(cleaned)
    if not match:
        return ""
    pct = match.group(1)
    details = f" ({match.group(2).strip()})" if match.group(2) else ""
    return f"🔋Аккумулятор: {pct}%{details}"


def _extract_device_id_line(cleaned: str, device_kind: str) -> str:
    imei_match = _RE_IMEI.search(cleaned)
    if imei_match:
        imei = imei_match.group(1)
        return f"📱IMEI {imei} ({imei[-4:]})"

    sn_match = _RE_SN.search(cleaned)
    if sn_match:
        sn = sn_match.group(1)
        prefix = "⌚" if device_kind == "watch" else "📱"
        return f"{prefix}S/N: {sn}"

    return ""


def parse_1c_raw_text(raw: str) -> Parsed1CItem:
    """Разобрать сырой текст ценника 1С в структурированный объект."""
    cleaned = clean_input_text(raw)
    device_kind = _detect_device_kind(cleaned)
    return Parsed1CItem(
        raw_text=raw or "",
        cleaned_text=cleaned,
        title=_extract_title(cleaned, raw),
        price=_extract_price(cleaned),
        device_kind=device_kind,
        triggers=_extract_triggers(cleaned),
        replaced_components=_extract_replaced_components(cleaned),
        kit_line=_extract_kit_line(cleaned, device_kind),
        battery_line=_extract_battery_line(cleaned),
        device_id_line=_extract_device_id_line(cleaned, device_kind),
    )


def _build_repair_line(item: Parsed1CItem, conditions: ConditionFlags) -> str:
    # Режим «Обменка»: не активирован + состояние нового — строка о ремонте не нужна.
    if conditions.not_activated and conditions.new_condition:
        return ""

    if item.device_kind == "watch":
        base = "🧾Оригинальные часы"
    elif item.device_kind == "phone":
        base = "🧾Телефон оригинальный"
    else:
        base = "🧾Оригинальное устройство"

    if item.replaced_components:
        return f"{base}, менялся {', '.join(item.replaced_components)}"
    return f"{base}, без признаков ремонта"


def _build_condition_lines(item: Parsed1CItem, conditions: ConditionFlags) -> List[str]:
    lines: List[str] = []
    if conditions.excellent:
        lines.append("✨Отличное внешнее состояние")
    if conditions.good:
        lines.append("👍Хорошее внешнее состояние")
    if conditions.not_activated:
        lines.append("📅Не активирован")
    if conditions.new_condition:
        if item.device_kind == "watch":
            lines.append("🆕Состояние новых часов")
        elif item.device_kind == "phone":
            lines.append("🆕Состояние нового телефона")
        else:
            lines.append("🆕Состояние нового устройства")
    return lines


def render_1c_post(
    item: Parsed1CItem,
    conditions: Optional[ConditionFlags] = None,
    footer: Optional[str] = None,
) -> str:
    """Собрать готовый текст поста из разобранного ценника 1С."""
    cond = conditions or ConditionFlags()
    chunks: List[str] = []

    if item.title:
        chunks.append(f"🔥{item.title} (Б/у, Оригинал)🔥")

    if item.price is not None:
        chunks.append(f"💵Цена: {item.price}р.")

    body_lines: List[str] = []
    body_lines.extend(item.triggers)

    repair_line = _build_repair_line(item, cond)
    if repair_line:
        body_lines.append(repair_line)

    body_lines.extend(_build_condition_lines(item, cond))

    if item.kit_line:
        body_lines.append(item.kit_line)
    if item.battery_line:
        body_lines.append(item.battery_line)
    if item.device_id_line:
        body_lines.append(item.device_id_line)

    if body_lines:
        chunks.append("\n".join(body_lines))

    footer_clean = (footer or "").strip()
    if footer_clean:
        chunks.append(f"——————————————\n{footer_clean}")

    return "\n\n".join(chunks).strip()


def draft_has_media(post: Optional[dict]) -> bool:
    """Проверить, прикреплены ли к черновику фото или видео."""
    if not isinstance(post, dict):
        return False
    photos = post.get("photos") or []
    videos = post.get("videos") or []
    return bool((isinstance(photos, list) and photos) or (isinstance(videos, list) and videos))


def split_drafts_by_media(drafts: List[dict]) -> tuple[List[dict], List[dict]]:
    """Разделить черновики на готовые (с медиа) и ожидающие медиа."""
    ready: List[dict] = []
    awaiting_media: List[dict] = []
    for post in drafts or []:
        if not isinstance(post, dict):
            continue
        if draft_has_media(post):
            ready.append(post)
        else:
            awaiting_media.append(post)
    return ready, awaiting_media
