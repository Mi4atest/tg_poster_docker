"""Конфиг печатного PDF-прайса iPhone (A4)."""
from __future__ import annotations

# Коды б/у-товаров, которые попадают в блок «ОБМЕННЫЕ iPhone».
TRADEIN_PRODUCT_CODES = frozenset({"2614", "4181", "7937", "6935"})

TITLE = "Актуальные цены на Новые iPhone"
SUBTITLE = "Указанные цены представлены со скидкой за наличный расчёт"
TRADEIN_SECTION_TITLE = "ОБМЕННЫЕ iPhone (без комплекта)"
FOOTER_NOTE = "Цены в рублях (₽). Наличие меняется в течение дня — уточняйте у менеджера."

# Порядок моделей в прайсе (ключ сортировки → подпись для печати).
MODEL_SORT_ORDER: tuple[str, ...] = (
    "13",
    "13 Pro",
    "13 Pro Max",
    "14",
    "14 Plus",
    "14 Pro",
    "14 Pro Max",
    "15",
    "15 Plus",
    "15 Pro",
    "15 Pro Max",
    "16",
    "16 Plus",
    "16E",
    "16 Pro",
    "16 Pro Max",
    "17E",
    "17",
    "Air",
    "17 Pro",
    "17 Pro Max",
    "18 Pro",
    "18 Pro Max",
)

# Легаси-порог для обратной совместимости split_new_into_columns.
RIGHT_COLUMN_START_MODEL = "17 Pro"

# Поля и геометрия A4 (мм).
PAGE_MARGIN_MM = 9.0
PAGE_MARGIN_TOP_MM = 9.0
PAGE_MARGIN_BOTTOM_MM = 8.0
COLUMN_GAP_MM = 6.5

# Типографика (pt).
TITLE_FONT_SIZE = 14.0
SUBTITLE_FONT_SIZE = 8.5
DATE_FONT_SIZE = 8.5
LEGEND_FONT_SIZE = 7.8
FOOTER_FONT_SIZE = 7.0
SECTION_FONT_SIZE = 9.5

BODY_FONT_SIZE = 10.0
MIN_BODY_FONT_SIZE = 6.0
MAX_BODY_FONT_SIZE = 10.5
MULTIPAGE_BODY_FONT_SIZE = 8.5
BODY_LEADING = 11.2
BLANK_LINE_FACTOR = 0.35

# Уровни вертикальной плотности при авто-подборе на 1 лист A4 (1.0 = комфортно).
DENSITY_LEVELS: tuple[float, ...] = (1.0, 0.88, 0.76, 0.64, 0.52)

# Маркеры и легенда наличия.
STOCK_MARKER = "•"
STOCK_LEGEND = "• — в наличии"
STOCK_LEGEND_IN_STOCK = "В наличии"
STOCK_LEGEND_ON_ORDER = "Под заказ"
