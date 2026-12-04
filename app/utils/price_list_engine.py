"""Парсер и компаратор полного текстового прайс-листа (порт price-engine.js)."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# 1. Словари
# ---------------------------------------------------------------------------

COLORS: Dict[str, str] = {
    "⚫️": "black", "⚫": "black", "black": "black", "чёрный": "black", "черный": "black",
    "midnight": "black", "noir": "black",
    "⚪️": "white", "⚪": "white", "white": "white", "белый": "white",
    "starlight": "white", "silver": "silver", "серебристый": "silver",
    "🔵": "blue", "blue": "blue", "синий": "blue", "голубой": "blue",
    "🟡": "yellow", "yellow": "yellow", "жёлтый": "yellow", "желтый": "yellow",
    "🌸": "pink", "pink": "pink", "розовый": "pink", "rose": "rose",
    "🟢": "green", "green": "green", "зелёный": "green", "зеленый": "green",
    "🟣": "purple", "purple": "purple", "фиолетовый": "purple",
    "🟠": "orange", "orange": "orange", "оранжевый": "orange", "cosmic orange": "orange",
    "🔴": "red", "red": "red", "красный": "red",
    "gray": "gray", "grey": "gray", "серый": "gray",
    "spacegray": "spacegray", "space grey": "spacegray", "space gray": "spacegray",
    "spacegrey": "spacegray",
    # Apple Watch 12 finishes
    "lightgold": "lightgold", "light gold": "lightgold",
    "darkbronze": "darkbronze", "dark bronze": "darkbronze",
    "olive": "darkbronze",
}

SIM: Dict[str, str] = {
    "esim": "esim", "e-sim": "esim", "e sim": "esim",
    "sim": "sim",
    "dualsim": "dualsim", "dual sim": "dualsim", "1+1": "dualsim",
    "sim+esim": "dualsim", "sim + esim": "dualsim", "sim&esim": "dualsim",
    "nano-sim": "sim", "nanosim": "sim",
}

CONDITIONS: Dict[str, str] = {
    "new": "new", "новые": "new", "новый": "new",
    "tradein": "tradein", "обменки": "tradein", "обменка": "tradein",
    "trade": "tradein", "trade-in": "tradein",
    "rfb": "rfb", "восстановленные": "rfb", "восстановленный": "rfb",
    "refurbished": "rfb",
}

CATEGORIES: Dict[str, str] = {
    "iphone": "iphone", "айфон": "iphone",
    "ipad": "ipad", "айпад": "ipad",
    "watch": "watch", "applewatch": "watch", "apple watch": "watch", "часы": "watch",
    "airpods": "airpods", "аэрподс": "airpods", "наушники": "airpods",
    "pencil": "pencil", "applepencil": "pencil", "apple pencil": "pencil",
    "airtag": "airtag", "эйртаг": "airtag",
    "macbook": "macbook", "макбук": "macbook", "mac": "macbook",
    "vision": "vision", "visionpro": "vision", "vision pro": "vision",
}

SECTION_EMOJI: Dict[str, str] = {
    "📱": "iphone", "🔄": "iphone", "♻️": "iphone", "♻": "iphone",
    "📋": "ipad",
    "⌚": "watch",
    "🎧": "airpods",
    "✏️": "pencil", "✏": "pencil",
    "🗺️": "airtag", "🗺": "airtag",
    "💻": "macbook",
    "🥽": "vision",
}

CONNECTORS: Dict[str, str] = {
    "usbc": "usbc", "usb-c": "usbc", "usb c": "usbc", "type-c": "usbc", "typec": "usbc",
    "lightning": "lightning",
}

NETWORK: Dict[str, str] = {
    "wifi": "wifi", "wi-fi": "wifi", "wi fi": "wifi",
    "cellular": "cellular", "lte": "cellular", "5g": "cellular",
}

IPHONE_VARIANT: Dict[str, str] = {
    "pro": "pro", "про": "pro",
    "max": "max", "макс": "max",
    "plus": "plus", "плюс": "plus",
    "air": "air", "эйр": "air",
    "e": "e",
}

KEY_FIELDS: Tuple[str, ...] = (
    "category", "condition", "family", "series", "model", "generation",
    "variant", "screen", "watch_size", "storage", "color", "sim",
    "connector", "year", "chip", "wifi", "cellular", "pack",
)

NON_CATALOG_CATEGORIES = frozenset({"pencil", "airtag", "macbook", "vision"})
NON_CATALOG_CONDITIONS = frozenset({"tradein", "rfb"})


@dataclass(frozen=True)
class Token:
    type: str
    value: str
    unit: Optional[str] = None
    raw: Optional[str] = None


@dataclass(frozen=True)
class ExtractedPrice:
    price: Optional[int]
    rest: str
    empty_price: bool = False
    from_price: bool = False


@dataclass
class ParseContext:
    category: Optional[str] = None
    condition: str = "new"
    family: Optional[str] = None
    series: Optional[str] = None
    model: Optional[str] = None
    generation: Optional[str] = None
    variant: Optional[str] = None
    sim: Optional[str] = None
    wifi: bool = False
    network: Optional[str] = None
    connector: Optional[str] = None
    chip: Optional[str] = None
    year: Optional[str] = None
    screen: Optional[str] = None


@dataclass
class SectionInfo:
    category: Optional[str]
    condition: Optional[str] = None
    is_section: bool = True
    header_text: Optional[str] = None


@dataclass
class PriceProduct:
    raw: str = ""
    display_name: str = ""
    line_no: int = 0
    category: Optional[str] = None
    family: Optional[str] = None
    series: Optional[str] = None
    model: Optional[str] = None
    generation: Optional[str] = None
    variant: Optional[str] = None
    storage: Optional[str] = None
    color: Optional[str] = None
    sim: Optional[str] = None
    connector: Optional[str] = None
    year: Optional[str] = None
    chip: Optional[str] = None
    screen: Optional[str] = None
    watch_size: Optional[str] = None
    wifi: bool = False
    cellular: bool = False
    pack: Optional[str] = None
    condition: str = "new"
    price: Optional[int] = None
    key: str = ""


@dataclass
class ParsedPriceList:
    by_key: Dict[str, PriceProduct]
    items: List[PriceProduct]
    duplicates: List[PriceProduct]


@dataclass(frozen=True)
class PriceChangeEntry:
    key: str
    name: str
    old_price: int
    new_price: int
    diff: int
    suspicious: bool
    product: PriceProduct


@dataclass(frozen=True)
class PriceAddedEntry:
    key: str
    name: str
    price: int
    product: PriceProduct
    was_empty: bool = False


@dataclass(frozen=True)
class PriceRemovedEntry:
    key: str
    name: str
    price: Optional[int]
    product: PriceProduct


@dataclass
class PriceCompareResult:
    changes: List[PriceChangeEntry] = field(default_factory=list)
    added: List[PriceAddedEntry] = field(default_factory=list)
    removed: List[PriceRemovedEntry] = field(default_factory=list)
    duplicates: List[dict] = field(default_factory=list)
    old_parsed: Optional[ParsedPriceList] = None
    new_parsed: Optional[ParsedPriceList] = None


def lookup(dictionary: Dict[str, str], token: Optional[str]) -> Optional[str]:
    if token is None or token == "":
        return None
    raw = str(token).strip()
    if raw in dictionary:
        return dictionary[raw]
    lower = raw.lower()
    if lower in dictionary:
        return dictionary[lower]
    compact = re.sub(r"[\s_-]+", "", lower)
    if compact in dictionary:
        return dictionary[compact]
    return None


# ---------------------------------------------------------------------------
# 2. Нормализация и токенизация
# ---------------------------------------------------------------------------

def normalize(text: str) -> str:
    if not text:
        return ""
    s = unicodedata.normalize("NFC", str(text))

    s = re.sub(r"[—–−‒]", "-", s)
    s = s.replace("₽", " руб ")
    s = s.replace(",", " ")
    s = re.sub(r"[()（）]", " ", s)
    s = re.sub(r'["«»„”]', " ", s)

    s = re.sub(r"sim\s*\+\s*esim", " dualsim ", s, flags=re.IGNORECASE)
    s = re.sub(r"1\s*\+\s*1", " dualsim ", s)
    s = re.sub(r"dual\s*sim", " dualsim ", s, flags=re.IGNORECASE)
    s = re.sub(r"e[-\s]?sim", " esim ", s, flags=re.IGNORECASE)
    s = re.sub(r"usb[-\s]?c", " usbc ", s, flags=re.IGNORECASE)
    s = re.sub(r"wi[-\s]?fi", " wifi ", s, flags=re.IGNORECASE)
    s = re.sub(r"space\s*gr[ae]y", " spacegray ", s, flags=re.IGNORECASE)
    s = re.sub(r"light\s*gold", " lightgold ", s, flags=re.IGNORECASE)
    s = re.sub(r"dark\s*bronze", " darkbronze ", s, flags=re.IGNORECASE)
    s = re.sub(r"type[-\s]?c", " usbc ", s, flags=re.IGNORECASE)
    s = re.sub(r"pro\s*max", " pro max ", s, flags=re.IGNORECASE)

    s = re.sub(
        r"(^|[^0-9A-Za-zА-Яа-яЁё])мм(?=[^0-9A-Za-zА-Яа-яЁё]|$)",
        r"\1 mm ",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"(^|[^0-9A-Za-zА-Яа-яЁё])шт\.?(?=[^0-9A-Za-zА-Яа-яЁё]|$)",
        r"\1 pack ",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"(\d+)\s*шт\.?", r" \1 pack ", s, flags=re.IGNORECASE)

    s = re.sub(r"(\d+)\s*(гб|gb)", r"\1gb", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+)\s*(тб|tb)", r"\1tb", s, flags=re.IGNORECASE)

    s = re.sub(r"[A-Za-zА-Яа-яЁё]+", lambda m: m.group(0).lower(), s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def extract_price(line: str) -> ExtractedPrice:
    raw = str(line)

    # «… — запрос» / «запрос» — явно без цены (защита от 4-значного года вроде 2025)
    req_match = re.search(r"[-—–]\s*запрос\s*$", raw, flags=re.IGNORECASE)
    if req_match:
        return ExtractedPrice(
            price=None,
            rest=raw[: req_match.start()].strip(),
            empty_price=True,
        )

    # «от 53900₽» / «от 999₽»
    from_match = re.search(r"\bот\s+(\d{3,})\s*₽?\s*$", raw, flags=re.IGNORECASE)
    if from_match:
        rest = re.sub(r"[-—–]\s*$", "", raw[: from_match.start()]).strip()
        return ExtractedPrice(price=int(from_match.group(1)), rest=rest, from_price=True)

    # Явная валюта: 3+ цифр с ₽
    rub_match = re.search(r"(\d{3,})\s*₽\s*$", raw)
    if rub_match:
        rest = re.sub(r"[-—–]\s*$", "", raw[: rub_match.start()]).strip()
        return ExtractedPrice(price=int(rub_match.group(1)), rest=rest)

    # Форма «… — 999» / «… — 71500»
    dash_match = re.search(r"[-—–]\s*(\d{3,})\s*$", raw)
    if dash_match:
        return ExtractedPrice(price=int(dash_match.group(1)), rest=raw[: dash_match.start()].strip())

    # Чистая цена в конце строки: 4+ цифр (чтобы не путать с 256/512)
    price_match = re.search(r"(\d{4,})\s*$", raw)
    if price_match:
        rest = re.sub(r"[-—–]\s*$", "", raw[: price_match.start()]).strip()
        return ExtractedPrice(price=int(price_match.group(1)), rest=rest)

    # Явная пустая цена: строка заканчивается на тире
    if re.search(r"[-—–]\s*$", raw.strip()):
        rest = re.sub(r"[-—–]\s*$", "", raw).strip()
        return ExtractedPrice(price=None, rest=rest, empty_price=True)

    # Legacy: последнее 4+ значное число (но не год в скобках вроде (2025))
    all_matches = list(re.finditer(r"\b(\d{4,})\b", raw))
    for match in reversed(all_matches):
        val = int(match.group(1))
        before = raw[: match.start()].rstrip()
        after = raw[match.end() :].lstrip()
        if 2020 <= val <= 2035 and (before.endswith("(") or before.endswith(",")) and after.startswith(")"):
            continue
        rest = re.sub(
            r"[-—–]\s*$",
            "",
            raw[: match.start()] + raw[match.end() :],
        ).strip()
        return ExtractedPrice(price=val, rest=rest)

    return ExtractedPrice(price=None, rest=raw.strip(), empty_price=False)


def tokenize(line: str) -> List[Token]:
    normalized = normalize(line)
    if not normalized:
        return []

    tokens: List[Token] = []
    parts = [p for p in re.split(r"(\s+|•)", normalized) if p and not p.isspace()]

    for part in parts:
        if part == "•":
            tokens.append(Token(type="bullet", value="•"))
            continue

        storage = re.match(r"^(\d+)(gb|tb)$", part, flags=re.IGNORECASE)
        if storage:
            tokens.append(Token(type="storage", value=storage.group(1), unit=storage.group(2).lower()))
            continue

        inch = re.match(r'^(\d+(?:\.\d+)?)"$', part)
        if inch:
            tokens.append(Token(type="screen", value=inch.group(1)))
            continue

        mm = re.match(r"^(\d{2})mm$", part, flags=re.IGNORECASE)
        if mm:
            tokens.append(Token(type="watchSize", value=mm.group(1)))
            continue

        if re.match(r"^20[2-3]\d$", part):
            tokens.append(Token(type="year", value=part))
            continue

        if re.match(r"^[am]\d{1,2}$", part, flags=re.IGNORECASE):
            tokens.append(Token(type="chip", value=part.lower()))
            continue

        if part.isdigit():
            tokens.append(Token(type="number", value=part))
            continue

        glued_e = re.match(r"^(1[1-9]|20)e$", part, flags=re.IGNORECASE)
        if glued_e:
            tokens.append(Token(type="number", value=glued_e.group(1)))
            tokens.append(Token(type="variant", value="e"))
            continue

        color = lookup(COLORS, part)
        if color:
            tokens.append(Token(type="color", value=color, raw=part))
            continue

        sim = lookup(SIM, part)
        if sim:
            tokens.append(Token(type="sim", value=sim))
            continue

        conn = lookup(CONNECTORS, part)
        if conn:
            tokens.append(Token(type="connector", value=conn))
            continue

        net = lookup(NETWORK, part)
        if net:
            tokens.append(Token(type="network", value=net))
            continue

        variant = lookup(IPHONE_VARIANT, part)
        if variant:
            tokens.append(Token(type="variant", value=variant))
            continue

        tokens.append(Token(type="word", value=part))

    return tokens


# ---------------------------------------------------------------------------
# 3. Контекст и секции
# ---------------------------------------------------------------------------

def detect_section(line: str) -> Optional[SectionInfo]:
    trimmed = line.strip()
    if not trimmed:
        return None

    category: Optional[str] = None
    condition: Optional[str] = None

    for emoji, cat in SECTION_EMOJI.items():
        if trimmed.startswith(emoji) or emoji in trimmed:
            category = cat
            break

    norm = normalize(trimmed)
    cond: Optional[str] = None
    if re.search(r"обменк", norm):
        cond = "tradein"
    elif re.search(r"\brfb\b|восстановлен", norm):
        cond = "rfb"
    elif re.search(r"нов(ые|ый|ое)", norm):
        cond = "new"
    else:
        for part in norm.split():
            c = lookup(CONDITIONS, part)
            if c:
                cond = c
                break

    if cond:
        condition = cond

    if not category:
        compact_norm = norm.replace(" ", "")
        for key, cat in CATEGORIES.items():
            if key in norm or key.replace(" ", "") in compact_norm:
                category = cat
                break

    has_emoji = any(e in trimmed for e in SECTION_EMOJI)
    looks_like_section = has_emoji or (
        bool(
            re.match(
                r"^\s*(iphone|ipad|airpods|apple\s*watch|watch|pencil|airtag|macbook|vision)",
                trimmed,
                flags=re.IGNORECASE,
            )
        )
        and bool(re.search(r"\([^)]+\)", trimmed))
    )

    if not category and re.search(r"восстановлен|rfb", trimmed, flags=re.IGNORECASE):
        return SectionInfo(category="iphone", condition=condition or "rfb", is_section=True)

    if has_emoji or (looks_like_section and category):
        return SectionInfo(
            category=category,
            condition=condition or ("new" if category else None),
            is_section=True,
        )

    extracted = extract_price(trimmed)
    if category and extracted.price is None and "•" not in trimmed:
        words = norm.split()
        if len(words) <= 5 and not re.search(r"\d{4,}", trimmed):
            is_pure_header = bool(
                re.match(r"^(🎧|✏️|✏|🗺️|🗺|⌚|📋|📱|🔄|♻️|♻|💻|🥽)", trimmed)
                or re.match(
                    r"^(airpods|apple pencil|pencil|airtag|apple watch|ipad air|ipad)\s*$",
                    trimmed,
                    flags=re.IGNORECASE,
                )
                or re.match(
                    r"^(iphone|ipad|watch|airpods|pencil|airtag|macbook|vision)\s*\([^)]+\)\s*$",
                    trimmed,
                    flags=re.IGNORECASE,
                )
                or re.match(
                    r"^(iphone|ipad|apple watch|airpods|pencil|airtag)\s*$",
                    trimmed,
                    flags=re.IGNORECASE,
                )
            )
            if (
                is_pure_header
                and not re.match(r"^\s*iphone\s+\S", trimmed, flags=re.IGNORECASE)
                and not re.match(r"^\s*ipad\s+\d", trimmed, flags=re.IGNORECASE)
            ):
                return SectionInfo(
                    category=category,
                    condition=condition or "new",
                    is_section=True,
                    header_text=trimmed,
                )

    return None


def apply_section(section: SectionInfo) -> ParseContext:
    return ParseContext(category=section.category, condition=section.condition or "new")


def is_bullet_item(line: str) -> bool:
    return bool(re.match(r"^\s*[•·▪▸►]", line)) or line.strip().startswith("*")


def has_price_or_empty(line: str) -> bool:
    extracted = extract_price(line)
    return extracted.price is not None or extracted.empty_price


def is_context_line(line: str, ctx: ParseContext) -> bool:
    trimmed = line.strip()
    if not trimmed:
        return False
    if is_bullet_item(trimmed):
        return False
    if detect_section(trimmed):
        return False
    if has_price_or_empty(trimmed):
        return False
    norm = normalize(trimmed)
    if not norm:
        return False
    return bool(
        re.search(r"\b(iphone|ipad|airpods|watch|se\d|pencil|airtag|macbook|vision)\b", norm, flags=re.IGNORECASE)
        or (ctx.category and not has_price_or_empty(trimmed))
    )


def is_item_line(line: str) -> bool:
    trimmed = line.strip()
    if not trimmed:
        return False
    if detect_section(trimmed):
        return False
    if is_bullet_item(trimmed):
        return True
    if has_price_or_empty(trimmed):
        return True
    return False


# ---------------------------------------------------------------------------
# 4. Экстракторы атрибутов
# ---------------------------------------------------------------------------

def _take_storage(tokens: List[Token]) -> Optional[str]:
    for t in tokens:
        if t.type == "storage":
            return t.value
        if t.type == "number" and t.value in ("64", "128", "256", "512", "1024", "1"):
            return None if t.value == "1" else t.value
    return None


def _take_storage_from_context_numbers(tokens: List[Token], generation: Optional[str]) -> Optional[str]:
    for t in tokens:
        if t.type == "storage":
            return t.value
        if t.type == "number":
            if generation and t.value == generation:
                continue
            if t.value in ("64", "128", "256", "512", "1024"):
                return t.value
    return None


def _take_color(tokens: List[Token]) -> Optional[str]:
    for t in tokens:
        if t.type == "color":
            return t.value
    return None


def _take_sim(tokens: List[Token]) -> Optional[str]:
    for t in tokens:
        if t.type == "sim":
            return t.value
    return None


def _take_connector(tokens: List[Token]) -> Optional[str]:
    for t in tokens:
        if t.type == "connector":
            return t.value
    return None


def _take_year(tokens: List[Token]) -> Optional[str]:
    for t in tokens:
        if t.type == "year":
            return t.value
    return None


def _take_chip(tokens: List[Token]) -> Optional[str]:
    for t in tokens:
        if t.type == "chip":
            return t.value
    return None


def _take_screen(tokens: List[Token]) -> Optional[str]:
    for t in tokens:
        if t.type == "screen":
            return t.value
    return None


def _take_watch_size(tokens: List[Token]) -> Optional[str]:
    for t in tokens:
        if t.type == "watchSize":
            return t.value
        if t.type == "number" and t.value in ("40", "41", "42", "44", "45", "46", "49"):
            return t.value
    return None


def _take_network_flags(tokens: List[Token]) -> Tuple[bool, bool]:
    wifi = any(t.type == "network" and t.value == "wifi" for t in tokens)
    cellular = any(t.type == "network" and t.value == "cellular" for t in tokens)
    return wifi, cellular


# ---------------------------------------------------------------------------
# 5. Парсеры семейств
# ---------------------------------------------------------------------------

def _parse_iphone(tokens: List[Token], ctx: ParseContext) -> dict:
    partial: dict = {
        "category": "iphone",
        "family": "iphone",
        "condition": ctx.condition or "new",
    }

    storage = _take_storage(tokens)
    nums = [t.value for t in tokens if t.type == "number"]
    generation = ctx.generation or ctx.model

    for n in nums:
        v = int(n)
        if 11 <= v <= 20:
            generation = str(v)
            break

    if not generation and ctx.model and re.match(r"^\d{2}$", ctx.model):
        generation = ctx.model

    variants: List[str] = []
    for t in tokens:
        if t.type == "variant":
            variants.append(t.value)
        elif t.type == "word":
            v = lookup(IPHONE_VARIANT, t.value)
            if v:
                variants.append(v)

    if ctx.variant:
        for v in str(ctx.variant).split("+"):
            if v and v not in variants:
                variants.append(v)

    variant: Optional[str] = None
    if "air" in variants:
        variant = "air"
    elif "e" in variants and "pro" not in variants:
        variant = "e"
    elif "plus" in variants:
        variant = "plus"
    elif "pro" in variants and "max" in variants:
        variant = "promax"
    elif "pro" in variants:
        variant = "pro"
    elif "e" in variants:
        variant = "e"

    for t in tokens:
        glued_e = re.match(r"^(1[1-9]|20)e$", str(t.value or ""), flags=re.IGNORECASE)
        if glued_e:
            generation = glued_e.group(1)
            variant = "e"

    partial["generation"] = generation
    partial["model"] = generation
    partial["variant"] = variant
    partial["series"] = "-".join(p for p in ("iphone", generation, variant) if p)
    partial["storage"] = storage or _take_storage_from_context_numbers(tokens, generation)
    partial["color"] = _take_color(tokens)
    partial["sim"] = _take_sim(tokens) or ctx.sim
    partial["connector"] = _take_connector(tokens)
    return partial


def _parse_ipad(tokens: List[Token], ctx: ParseContext) -> dict:
    partial: dict = {
        "category": "ipad",
        "family": ctx.family or "ipad",
        "condition": ctx.condition or "new",
    }

    words = [t.value for t in tokens]
    if "air" in words or ctx.family == "ipadair":
        partial["family"] = "ipadair"
    elif "pro" in words or ctx.family == "ipadpro":
        partial["family"] = "ipadpro"
    elif "mini" in words or ctx.family == "ipadmini":
        partial["family"] = "ipadmini"
    else:
        partial["family"] = "ipad"

    storage = _take_storage(tokens)
    is_air_or_pro = partial["family"] in ("ipadair", "ipadpro")

    screen = _take_screen(tokens) or ctx.screen
    if not screen and is_air_or_pro:
        for t in tokens:
            if t.type == "number" and t.value in ("11", "12", "13"):
                screen = t.value
                break
    partial["screen"] = screen

    if not is_air_or_pro:
        for t in tokens:
            if t.type == "number":
                v = int(t.value)
                if 7 <= v <= 15 and t.value != storage:
                    partial["generation"] = t.value
                    partial["model"] = t.value
                    break

    if not partial.get("model") and ctx.model:
        partial["model"] = ctx.model
    if not partial.get("generation") and ctx.generation:
        partial["generation"] = ctx.generation

    partial["chip"] = _take_chip(tokens) or ctx.chip
    partial["year"] = _take_year(tokens) or ctx.year
    partial["storage"] = storage
    partial["color"] = _take_color(tokens)
    wifi, cellular = _take_network_flags(tokens)
    partial["wifi"] = wifi or ctx.wifi
    partial["cellular"] = cellular
    partial["series"] = partial["family"]
    return partial


def _extract_watch_series_from_norm(norm: str) -> Optional[str]:
    if not norm:
        return None
    if re.search(r"\bse\s*3\b|\bse3\b", norm):
        return "se3"
    if re.search(r"\bse\s*2\b|\bse2\b", norm):
        return "se2"
    if re.search(r"\bse\b", norm) and not re.search(r"\bseries\b", norm) and not re.search(r"\bwatch\s+\d", norm):
        return "se"
    series_num = re.search(r"\bseries\s*(\d{1,2})\b", norm)
    if series_num:
        return "series" + series_num.group(1)
    watch_num = re.search(r"\b(?:apple\s+)?watch\s+(\d{1,2})\b", norm)
    if watch_num:
        return "series" + watch_num.group(1)
    return None


def _format_watch_series_label(series: Optional[str]) -> str:
    if not series:
        return ""
    if re.match(r"^se\d*$", series, flags=re.IGNORECASE):
        return series.upper()
    m = re.match(r"^series(\d+)$", series, flags=re.IGNORECASE)
    if m:
        return m.group(1)
    if re.match(r"^\d{1,2}$", series):
        return series
    return re.sub(r"^series", "", series, flags=re.IGNORECASE)


def _parse_watch(tokens: List[Token], ctx: ParseContext) -> dict:
    partial: dict = {
        "category": "watch",
        "family": "watch",
        "condition": ctx.condition or "new",
    }

    glued = " ".join(t.value for t in tokens)
    series = ctx.series

    if re.search(r"\bse\s*3\b|\bse3\b", glued) or any(t.value == "se3" for t in tokens):
        series = "se3"
    elif re.search(r"\bse\s*2\b|\bse2\b", glued) or any(t.value == "se2" for t in tokens):
        series = "se2"
    elif re.search(r"\bse\b", glued) and not series:
        series = "se"

    series_num = re.search(r"\bseries\s*(\d+)\b", glued) or re.search(r"\bs\s*(\d+)\b", glued)
    if series_num:
        series = "series" + series_num.group(1)

    if not series and ctx.series:
        series = ctx.series

    sizes = ("40", "41", "42", "44", "45", "46", "49")
    for t in tokens:
        if t.type == "number" and t.value in ("7", "8", "9", "10", "11", "12") and t.value not in sizes:
            if ctx.family == "watch" or ctx.category == "watch" or re.search(r"\bseries\b|\bwatch\b", glued):
                series = "series" + t.value

    for t in tokens:
        if re.match(r"^se[23]$", t.value, flags=re.IGNORECASE):
            series = t.value.lower()

    has_model_token = any(
        re.match(r"^se", t.value, flags=re.IGNORECASE)
        or t.value in ("series", "watch")
        or (t.type == "number" and t.value in ("7", "8", "9", "10", "11", "12") and t.value not in sizes)
        for t in tokens
    )
    if ctx.series and not has_model_token:
        series = ctx.series
    elif not series and ctx.series:
        series = ctx.series

    partial["series"] = series
    partial["model"] = series
    partial["watch_size"] = _take_watch_size(tokens)
    partial["color"] = _take_color(tokens)
    return partial


def _parse_airpods(tokens: List[Token], ctx: ParseContext) -> dict:
    partial: dict = {
        "category": "airpods",
        "family": "airpods",
        "condition": ctx.condition or "new",
    }

    glued = " ".join(t.value for t in tokens)
    model = "standard"
    generation: Optional[str] = None
    variant: Optional[str] = None

    if re.search(r"\bmax\b", glued):
        model = "max"
        for t in tokens:
            if t.type == "number" and t.value in ("1", "2"):
                generation = t.value
        if not generation:
            generation = "2"
    elif re.search(r"\bpro\b", glued):
        model = "pro"
        for t in tokens:
            if t.type == "number" and t.value in ("1", "2", "3"):
                generation = t.value
    else:
        for t in tokens:
            if t.type == "number" and t.value in ("1", "2", "3", "4", "5", "6"):
                generation = t.value
        if re.search(r"\bwcc\b", glued):
            variant = "wcc"
        elif re.search(r"\banc\b", glued):
            variant = "anc"

    partial["model"] = model
    partial["generation"] = generation
    partial["variant"] = variant
    partial["series"] = "-".join(p for p in ("airpods", model, generation, variant) if p)
    partial["connector"] = _take_connector(tokens)
    partial["color"] = _take_color(tokens)
    return partial


def _parse_pencil(tokens: List[Token], ctx: ParseContext) -> dict:
    partial: dict = {
        "category": "pencil",
        "family": "pencil",
        "condition": ctx.condition or "new",
    }
    glued = " ".join(t.value for t in tokens)
    if re.search(r"\bpro\b", glued):
        partial["model"] = "pro"
    elif _take_connector(tokens) == "usbc" or re.search(r"\busbc\b", glued):
        partial["model"] = "usbc"
        partial["connector"] = "usbc"
    else:
        for t in tokens:
            if t.type == "number" and t.value == "2":
                partial["model"] = "2"
                partial["generation"] = "2"
        if not partial.get("model"):
            partial["model"] = ctx.model or "standard"
    partial["series"] = "pencil-" + partial["model"]
    return partial


def _parse_airtag(tokens: List[Token], ctx: ParseContext) -> dict:
    partial: dict = {
        "category": "airtag",
        "family": "airtag",
        "model": "airtag",
        "condition": ctx.condition or "new",
    }
    glued = " ".join(t.value for t in tokens)
    if re.search(r"\b4\b", glued) and re.search(r"\bpack\b", glued):
        partial["pack"] = "4"
    else:
        for t in tokens:
            if t.type == "number" and t.value == "4":
                partial["pack"] = "4"
    if not partial.get("pack"):
        partial["pack"] = "1"
    partial["series"] = "airtag-" + partial["pack"]
    return partial


def _parse_macbook(tokens: List[Token], ctx: ParseContext) -> dict:
    partial: dict = {
        "category": "macbook",
        "family": "macbook",
        "condition": ctx.condition or "new",
    }
    glued = " ".join(t.value for t in tokens)
    if re.search(r"\bair\b", glued):
        partial["variant"] = "air"
    if re.search(r"\bpro\b", glued):
        partial["variant"] = "pro"
    partial["chip"] = _take_chip(tokens) or ctx.chip
    partial["year"] = _take_year(tokens) or ctx.year
    partial["storage"] = _take_storage(tokens)
    partial["screen"] = _take_screen(tokens)
    partial["color"] = _take_color(tokens)
    model = "-".join(p for p in (partial.get("variant"), partial["chip"], partial["year"]) if p) or "macbook"
    partial["model"] = model
    partial["series"] = model
    return partial


def _parse_vision(tokens: List[Token], ctx: ParseContext) -> dict:
    partial: dict = {
        "category": "vision",
        "family": "vision",
        "condition": ctx.condition or "new",
        "model": "visionpro",
        "series": "visionpro",
    }
    for t in tokens:
        if t.type == "number" and t.value in ("1", "2"):
            partial["generation"] = t.value
            partial["series"] = "visionpro-" + t.value
    partial["storage"] = _take_storage(tokens)
    return partial


def _detect_category_from_tokens(tokens: List[Token], ctx: Optional[ParseContext]) -> Optional[str]:
    glued = " ".join(t.value for t in tokens)
    # Явные отдельные строки вроде «MacBook Neo 8/256 - 64900₽» после секции iPad
    if re.search(r"\bmacbook\b|\bмакбук\b", glued):
        return "macbook"
    if re.search(r"\bvision\b", glued):
        return "vision"
    if ctx and ctx.category:
        return ctx.category
    if re.search(r"\biphone\b|\bайфон\b", glued):
        return "iphone"
    if re.search(r"\bipad\b", glued):
        return "ipad"
    if re.search(r"\bairpods\b", glued):
        return "airpods"
    if re.search(r"\bpencil\b", glued):
        return "pencil"
    if re.search(r"\bairtag\b", glued):
        return "airtag"
    if re.search(r"\bwatch\b|\bse\d\b", glued):
        return "watch"
    if re.search(r"\bmac\b", glued):
        return "macbook"
    if re.search(r"\b(1[1-9]|20)\b", glued) and (
        re.search(r"\b(pro|про|max|макс|plus|air|e)\b", glued)
        or re.search(r"\d{2,4}gb|\b(64|128|256|512)\b", glued)
    ):
        return "iphone"
    if re.search(r"\bse[23]?\b", glued) and re.search(r"\b(40|42|44|46)\b", glued):
        return "watch"
    return ctx.category if ctx else None


def _parse_by_category(category: Optional[str], tokens: List[Token], ctx: ParseContext) -> dict:
    if category == "iphone":
        return _parse_iphone(tokens, ctx)
    if category == "ipad":
        return _parse_ipad(tokens, ctx)
    if category == "watch":
        return _parse_watch(tokens, ctx)
    if category == "airpods":
        return _parse_airpods(tokens, ctx)
    if category == "pencil":
        return _parse_pencil(tokens, ctx)
    if category == "airtag":
        return _parse_airtag(tokens, ctx)
    if category == "macbook":
        return _parse_macbook(tokens, ctx)
    if category == "vision":
        return _parse_vision(tokens, ctx)
    return {
        "category": category or "unknown",
        "family": category or "unknown",
        "condition": ctx.condition or "new",
        "storage": _take_storage(tokens),
        "color": _take_color(tokens),
        "sim": _take_sim(tokens),
        "connector": _take_connector(tokens),
        "year": _take_year(tokens),
        "chip": _take_chip(tokens),
    }


# ---------------------------------------------------------------------------
# 6. Контекстная строка → обновление стека
# ---------------------------------------------------------------------------

def _parse_context_header(line: str, ctx: ParseContext) -> ParseContext:
    nxt = replace(ctx)
    extracted = extract_price(line)
    tokens = tokenize(extracted.rest or line)
    cat = _detect_category_from_tokens(tokens, ctx) or ctx.category
    nxt.category = cat or nxt.category

    norm = normalize(line)
    if re.search(r"обменк", norm):
        nxt.condition = "tradein"
    if re.search(r"\brfb\b|восстановлен", norm):
        nxt.condition = "rfb"

    if cat == "iphone" or (not cat and re.search(r"\biphone\b", norm)):
        nxt.category = "iphone"
        nxt.family = "iphone"
        nxt.generation = None
        nxt.model = None
        nxt.variant = None
        nxt.sim = None
        partial = _parse_iphone(tokens, nxt)
        nxt.generation = partial.get("generation")
        nxt.model = partial.get("generation")
        nxt.variant = partial.get("variant")
        nxt.sim = _take_sim(tokens) or partial.get("sim")
    elif cat == "ipad" or re.search(r"\bipad\b", norm):
        nxt.category = "ipad"
        partial = _parse_ipad(tokens, nxt)
        nxt.family = partial.get("family")
        nxt.model = partial.get("model")
        nxt.generation = partial.get("generation")
        nxt.screen = partial.get("screen")
        nxt.chip = partial.get("chip")
        nxt.year = partial.get("year")
        if re.search(r"\bair\b", norm):
            nxt.family = "ipadair"
    elif cat == "watch" or re.search(r"\bwatch\b|\bse\b", norm):
        nxt.category = "watch"
        nxt.family = "watch"
        from_header = _extract_watch_series_from_norm(norm)
        if from_header:
            nxt.series = from_header
        partial = _parse_watch(tokens, nxt)
        if partial.get("series"):
            nxt.series = partial["series"]
    elif cat in ("airpods", "pencil", "airtag", "macbook", "vision"):
        nxt.category = cat
        nxt.family = cat

    return nxt


# ---------------------------------------------------------------------------
# 7. Сборка продукта и ключа
# ---------------------------------------------------------------------------

def build_display_name(
    raw_line: str,
    price: Optional[int],
    ctx: ParseContext,
    product: PriceProduct,
) -> str:
    name = re.sub(r"^\s*[•·▪▸►*]\s*", "", raw_line.strip())
    name = re.sub(r"\s*[-—–]\s*$", "", name)
    if price is not None:
        name = re.sub(rf"\s*[-—–]?\s*{price}\s*₽?\s*$", "", name)
    name = re.sub(r"\s*₽\s*$", "", name).strip()
    name = re.sub(r"\s*[-—–]\s*от\s*$", "", name, flags=re.IGNORECASE).strip()
    name = re.sub(r"\s+от\s*$", "", name, flags=re.IGNORECASE).strip()
    name = re.sub(r"\s*[-—–]\s*$", "", name).strip()

    is_iphone = product.category == "iphone" or ctx.category == "iphone"
    looks_short = (
        bool(re.match(r"^(?:\d+\s*gb|\d{2,4}\s*gb)", name, flags=re.IGNORECASE))
        or (is_iphone and not re.search(r"iphone", name, flags=re.IGNORECASE))
        or (product.category == "watch" and not re.search(r"\b(se\d*|series|watch)\b", name, flags=re.IGNORECASE))
    )

    if looks_short and is_iphone:
        bits: List[str] = []
        gen_or_model = ctx.generation or ctx.model
        if gen_or_model:
            bits.append(gen_or_model)
        if ctx.variant == "promax":
            bits.append("Pro Max")
        elif ctx.variant == "pro":
            bits.append("Pro")
        elif ctx.variant == "plus":
            bits.append("Plus")
        elif ctx.variant == "air":
            bits.append("Air")
        elif ctx.variant == "e":
            bits.append("e")

        if ctx.variant == "e" and gen_or_model:
            prefix_str = f"{gen_or_model}e"
        elif ctx.variant == "air" and not gen_or_model:
            prefix_str = "Air"
        else:
            prefix_str = " ".join(bits)

        if prefix_str and not re.match(rf"^{re.escape(prefix_str)}", name, flags=re.IGNORECASE):
            name = f"{prefix_str} {name}".strip()

    if looks_short and (ctx.category == "watch" or product.category == "watch"):
        series = product.series or ctx.series
        series_label = _format_watch_series_label(series)
        if series_label:
            already = bool(
                re.match(rf"^{re.escape(series_label)}\b", name, flags=re.IGNORECASE)
                or (re.match(r"^se\d*\b", name, flags=re.IGNORECASE) and re.match(r"^se", series_label, flags=re.IGNORECASE))
            )
            if not already:
                name = f"{series_label} {name}"

    if is_iphone:
        name = re.sub(r"^(iphone|айфон)\s+", "", name, flags=re.IGNORECASE)

    condition = product.condition or ctx.condition
    if condition == "rfb" and not re.search(r"\brfb\b", name, flags=re.IGNORECASE):
        name = f"{name.strip()} RFB"
    if condition == "tradein" and not re.search(r"обменк", name, flags=re.IGNORECASE):
        name = f"{name.strip()} (обменка)"

    return name or raw_line.strip()


def build_key(product: PriceProduct) -> str:
    parts: List[str] = []
    for fld in KEY_FIELDS:
        val = getattr(product, fld)
        if val is None or val == "" or val is False:
            continue
        if val is True:
            val = fld
        parts.append(str(val).lower())
    return "|".join(parts)


def build_product(line: str, ctx: ParseContext, *, line_no: int = 0) -> PriceProduct:
    original = line.strip()
    stripped = re.sub(r"^\s*[•·▪▸►*]\s*", "", original)
    extracted = extract_price(stripped)
    text_for_tokens = extracted.rest if extracted.rest is not None else stripped
    tokens = tokenize(text_for_tokens)

    category = _detect_category_from_tokens(tokens, ctx) or ctx.category or "unknown"
    partial = _parse_by_category(category, tokens, ctx)

    product = PriceProduct(raw=original, line_no=line_no)
    product.price = None if extracted.empty_price else extracted.price

    for k, v in partial.items():
        if hasattr(product, k):
            setattr(product, k, v)

    # Для явных не-контекстных категорий (например MacBook после iPad) не наследуем поля чужой секции
    same_category = (ctx.category is None) or (product.category == ctx.category)
    if same_category:
        if not product.sim and ctx.sim:
            product.sim = ctx.sim
        if not product.generation and ctx.generation:
            product.generation = ctx.generation
        if not product.model and ctx.model:
            product.model = ctx.model
        if not product.variant and ctx.variant:
            product.variant = ctx.variant
        if not product.series and ctx.series:
            product.series = ctx.series
        if not product.family and ctx.family:
            product.family = ctx.family
        if not product.chip and ctx.chip:
            product.chip = ctx.chip
        if not product.year and ctx.year:
            product.year = ctx.year
        if not product.screen and ctx.screen:
            product.screen = ctx.screen
        if ctx.condition:
            product.condition = ctx.condition

    if ctx.category and (not product.category or product.category == "unknown"):
        product.category = ctx.category

    if product.category == "iphone" and not product.generation and (ctx.generation or ctx.model):
        merged = _parse_iphone(tokens, ctx)
        for k, v in merged.items():
            if hasattr(product, k):
                setattr(product, k, v)
        product.condition = ctx.condition or product.condition
        if not product.sim and ctx.sim:
            product.sim = ctx.sim

    if product.category == "watch" and (not product.series or product.series == "se") and ctx.series:
        merged = _parse_watch(tokens, ctx)
        for k, v in merged.items():
            if hasattr(product, k):
                setattr(product, k, v)

    if product.category == "ipad":
        merged = _parse_ipad(tokens, ctx)
        product.family = product.family or merged.get("family")
        product.model = product.model or merged.get("model")
        product.generation = product.generation or merged.get("generation")
        product.screen = product.screen or merged.get("screen")
        product.chip = product.chip or merged.get("chip")
        product.year = product.year or merged.get("year")
        product.storage = product.storage or merged.get("storage")
        product.color = product.color or merged.get("color")
        product.wifi = product.wifi or bool(merged.get("wifi"))

    display_ctx = ctx if same_category else ParseContext(category=product.category, condition=product.condition)
    product.display_name = build_display_name(
        original,
        product.price,
        display_ctx,
        product,
    )
    product.key = build_key(product)
    return product


# ---------------------------------------------------------------------------
# 8. parse_prices
# ---------------------------------------------------------------------------

def parse_prices(text: str) -> ParsedPriceList:
    lines = str(text or "").splitlines()
    ctx = ParseContext()
    items: List[PriceProduct] = []
    key_counts: Dict[str, int] = {}
    duplicates: List[PriceProduct] = []

    for line_no, raw_line in enumerate(lines, start=1):
        trimmed = raw_line.strip()
        if not trimmed:
            continue

        section = detect_section(trimmed)
        if section and section.is_section:
            too_specific = bool(
                re.search(r"\biphone\s+\d", trimmed, flags=re.IGNORECASE)
                or re.search(r"\bipad\s+\d", trimmed, flags=re.IGNORECASE)
                or is_bullet_item(trimmed)
                or (has_price_or_empty(trimmed) and not any(e in trimmed for e in SECTION_EMOJI))
            )
            if not too_specific:
                ctx = apply_section(section)
                norm = normalize(trimmed)
                if section.category == "watch":
                    from_header = _extract_watch_series_from_norm(norm)
                    if from_header:
                        ctx.series = from_header
                if section.category == "ipad" and re.search(r"\bair\b", norm):
                    ctx.family = "ipadair"
                if section.category == "pencil":
                    ctx.family = "pencil"
                continue

        if is_context_line(trimmed, ctx) and not is_item_line(trimmed):
            ctx = _parse_context_header(trimmed, ctx)
            continue

        if is_item_line(trimmed) or has_price_or_empty(trimmed) or is_bullet_item(trimmed):
            if not ctx.category:
                stripped = re.sub(r"^\s*[•·▪▸►*]\s*", "", trimmed)
                tokens = tokenize(extract_price(stripped).rest or trimmed)
                cat = _detect_category_from_tokens(tokens, ctx)
                if cat:
                    ctx.category = cat
            product = build_product(trimmed, ctx, line_no=line_no)
            items.append(product)
            key_counts[product.key] = key_counts.get(product.key, 0) + 1
            continue

        if not has_price_or_empty(trimmed) and not is_bullet_item(trimmed):
            maybe_section = detect_section(trimmed)
            if maybe_section and maybe_section.category:
                ctx = apply_section(maybe_section)
            else:
                ctx = _parse_context_header(trimmed, ctx)

    by_key: Dict[str, PriceProduct] = {}
    for p in items:
        if key_counts.get(p.key, 0) > 1:
            duplicates.append(p)
        if p.key not in by_key:
            by_key[p.key] = p

    return ParsedPriceList(by_key=by_key, items=items, duplicates=duplicates)


# ---------------------------------------------------------------------------
# 9. Сравнение двух прайсов и форматирование строки diff
# ---------------------------------------------------------------------------

def is_suspicious_price_change(old_price: Optional[int], new_price: Optional[int]) -> bool:
    if old_price is None or new_price is None or old_price <= 0 or new_price <= 0:
        return False
    lo = min(old_price, new_price)
    hi = max(old_price, new_price)
    if hi / lo >= 5:
        return True
    diff = abs(new_price - old_price)
    rel = diff / old_price
    return rel >= 0.1 and diff >= 5000


def format_diff_line(name: str, old_price: int, new_price: int) -> str:
    diff = new_price - old_price
    sign = "+" if diff > 0 else ""
    return f"{name}: {old_price} → {new_price} ({sign}{diff}₽)"


def format_channel_diff_messages(
    entries: List[Tuple[str, int, int]],
    *,
    max_len: int = 4090,
) -> List[str]:
    """Формирует HTML-сообщения с копируемыми <pre>-блоками diff для канала."""
    if not entries:
        return []

    import html as html_lib

    title = "📋 <b>Изменения для канала</b> (нажмите на блок, чтобы скопировать):\n"
    wrapper_overhead = len(title) + len("<pre></pre>")
    chunk_limit = max(200, max_len - wrapper_overhead)

    escaped_lines = [
        html_lib.escape(format_diff_line(name, old_rub, new_rub))
        for name, old_rub, new_rub in entries
    ]

    chunks: List[str] = []
    current: List[str] = []
    for line in escaped_lines:
        candidate = "\n".join([*current, line]) if current else line
        if len(candidate) <= chunk_limit:
            current.append(line)
            continue
        if current:
            chunks.append("\n".join(current))
            current = []
        if len(line) <= chunk_limit:
            current.append(line)
        else:
            for start in range(0, len(line), chunk_limit):
                chunks.append(line[start : start + chunk_limit])
    if current:
        chunks.append("\n".join(current))

    return [
        f"{title if idx == 0 else ''}<pre>{chunk}</pre>"
        for idx, chunk in enumerate(chunks)
    ]


def compare_price_lists(old_text: str, new_text: str) -> PriceCompareResult:
    old_parsed = parse_prices(old_text)
    new_parsed = parse_prices(new_text)

    changes: List[PriceChangeEntry] = []
    added: List[PriceAddedEntry] = []
    removed: List[PriceRemovedEntry] = []

    duplicate_keys = {p.key for p in new_parsed.duplicates} | {p.key for p in old_parsed.duplicates}
    duplicates: List[dict] = []
    for key in sorted(duplicate_keys):
        new_dupes = [p for p in new_parsed.items if p.key == key]
        if len(new_dupes) > 1:
            duplicates.append({"key": key, "items": new_dupes, "side": "new"})
        old_dupes = [p for p in old_parsed.items if p.key == key]
        if len(old_dupes) > 1:
            duplicates.append({"key": key, "items": old_dupes, "side": "old"})

    for key, new_item in new_parsed.by_key.items():
        old_item = old_parsed.by_key.get(key)
        if not old_item:
            if new_item.price is not None:
                added.append(
                    PriceAddedEntry(
                        key=key,
                        name=new_item.display_name,
                        price=new_item.price,
                        product=new_item,
                    )
                )
            continue

        old_p = old_item.price
        new_p = new_item.price
        if old_p is not None and new_p is not None and old_p != new_p:
            diff = new_p - old_p
            changes.append(
                PriceChangeEntry(
                    key=key,
                    name=new_item.display_name,
                    old_price=old_p,
                    new_price=new_p,
                    diff=diff,
                    suspicious=is_suspicious_price_change(old_p, new_p),
                    product=new_item,
                )
            )
        elif old_p is None and new_p is not None:
            added.append(
                PriceAddedEntry(
                    key=key,
                    name=new_item.display_name,
                    price=new_p,
                    product=new_item,
                    was_empty=True,
                )
            )

    for key, old_item in old_parsed.by_key.items():
        if key not in new_parsed.by_key:
            removed.append(
                PriceRemovedEntry(
                    key=key,
                    name=old_item.display_name,
                    price=old_item.price,
                    product=old_item,
                )
            )

    return PriceCompareResult(
        changes=changes,
        added=added,
        removed=removed,
        duplicates=duplicates,
        old_parsed=old_parsed,
        new_parsed=new_parsed,
    )
