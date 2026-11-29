"""Листовая категория VK Market: не брать родителя «Смартфоны и гаджеты»."""

from app.workers.vk.product_publisher import VKProductPublisher


class _FakePublisher(VKProductPublisher):
    def __init__(self, tree):
        # Bypass real VK session init
        self.group_id = 1
        self.owner_id = -1
        self.vk = None
        self.upload = None
        self._categories_cache = {"items": tree}
        self._albums_cache = None
        self._last_api_call = 0
        self._min_api_interval = 0

    def get_market_categories(self):
        return self._categories_cache


def _smartphone_tree():
    return [
        {
            "id": 10001,
            "name": "Электроника",
            "children": [
                {
                    "id": 20003,
                    "name": "Смартфоны и гаджеты",
                    "children": [
                        {"id": 30012, "name": "Смартфоны"},
                        {"id": 30013, "name": "Мобильные телефоны"},
                        {
                            "id": 30014,
                            "name": "Смарт-часы и фитнес-браслеты",
                            "children": [
                                {"id": 40142, "name": "Смарт-часы"},
                            ],
                        },
                    ],
                }
            ],
        }
    ]


def test_find_category_prefers_leaf_smartphones():
    pub = _FakePublisher(_smartphone_tree())
    assert pub.find_category_id("смартфоны") == 30012


def test_find_category_watch_leaf():
    pub = _FakePublisher(_smartphone_tree())
    assert pub.find_category_id("часы") == 40142
