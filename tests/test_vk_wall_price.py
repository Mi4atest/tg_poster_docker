"""Тесты автопрайса на стене группы ВК."""
from datetime import datetime, timedelta, timezone

from app.bot.keyboards.settings_keyboard import get_settings_reports_keyboard
from app.utils.vk_channel_price_formatter import (
    DEFAULT_VK_WALL_FOOTER,
    build_vk_wall_price,
)
from app.utils.vk_channel_price_template import (
    extract_price_list_footer,
    parse_price_list_template,
)
from app.workers.vk.wall_price_updater import (
    describe_vk_wall_price_status,
    update_vk_wall_price_sync,
)
from tests.test_vk_channel_price import VK_MANUAL_PRICE


MSK = timezone(timedelta(hours=3))


class FakeSettings:
    def __init__(self, **cfg):
        self.wall = {
            "enabled": True,
            "post_id": 27470,
            "photo_attachment": "photo-129808251_457324073",
            "footer": DEFAULT_VK_WALL_FOOTER,
        }
        self.wall.update(cfg)
        self.saved = []

    def get_vk_wall_price_config(self):
        return dict(self.wall)

    def get_vk_channel_price_config(self):
        return {"marker_in_stock": "●", "marker_on_order": "○"}

    def set_vk_wall_price_binding(self, **kwargs):
        self.saved.append(kwargs)
        if kwargs.get("post_id") is not None:
            self.wall["post_id"] = kwargs["post_id"]
        if kwargs.get("photo_attachment") is not None:
            self.wall["photo_attachment"] = kwargs["photo_attachment"] or None
        if kwargs.get("enabled") is not None:
            self.wall["enabled"] = bool(kwargs["enabled"])


class FakeWallApi:
    def __init__(self, current):
        self.current = dict(current) if current else None
        self.calls = []
        self.next_id = 30001

    def get_by_id(self, post_id: int):
        self.calls.append(("get_by_id", post_id))
        if self.current and int(self.current["id"]) == int(post_id):
            return dict(self.current)
        return None

    def find_pinned_price_post(self):
        self.calls.append(("find_pinned",))
        if self.current and self.current.get("is_pinned"):
            return dict(self.current)
        return None

    def edit(self, post_id: int, message: str, attachments: str):
        self.calls.append(("edit", post_id, attachments, message))

    def post(self, message: str, attachments: str) -> int:
        self.calls.append(("post", attachments, message))
        new_id = self.next_id
        self.next_id += 1
        self.current = {
            "id": new_id,
            "text": message,
            "can_edit": 1,
            "is_pinned": 0,
            "date": int(datetime.now(MSK).timestamp()),
            "attachments": [
                {
                    "type": "photo",
                    "photo": {"owner_id": -129808251, "id": 457324073},
                }
            ],
        }
        return new_id

    def pin(self, post_id: int):
        self.calls.append(("pin", post_id))
        if self.current and int(self.current["id"]) == int(post_id):
            self.current["is_pinned"] = 1

    def delete(self, post_id: int):
        self.calls.append(("delete", post_id))


def _price_post(*, post_id=27470, can_edit=1, pinned=1):
    return {
        "id": post_id,
        "text": "🍏Актуальный прайс новой техники Apple на 20.12.2026🍏",
        "can_edit": can_edit,
        "is_pinned": pinned,
        "date": int(datetime(2026, 12, 16, 13, 57, tzinfo=MSK).timestamp()),
        "attachments": [
            {"type": "photo", "photo": {"owner_id": -129808251, "id": 457324073}}
        ],
    }


def test_extract_footer_from_vk_manual_price():
    footer = extract_price_list_footer(VK_MANUAL_PRICE)
    assert footer.startswith("Указанные цены являются ознакомительными.")
    assert "Подписывайся" in footer
    tpl = parse_price_list_template(VK_MANUAL_PRICE)
    assert all(s.title != "📱 Подписывайся:" for s in tpl.sections)


def test_build_vk_wall_price_header_slots_and_footer():
    tpl = parse_price_list_template(VK_MANUAL_PRICE)
    rendered = build_vk_wall_price(
        template=tpl,
        products=[],
        footer=DEFAULT_VK_WALL_FOOTER,
        now=datetime(2026, 12, 21, 2, 0, tzinfo=MSK),
        marker_in_stock="●",
        marker_on_order="○",
    )
    text = rendered.text
    assert text.startswith("🍏Актуальный прайс новой техники Apple на 21.12.2026🍏")
    assert "● — в наличии, ○ — на заказ (1–4 дня)" in text
    assert "Pencil Pro — 10500₽" in text
    assert "AirTag — 3500₽" in text
    assert "Watch 12" in text or "Apple Watch 12" in text
    assert "Указанные цены являются ознакомительными." in text
    assert "Подписывайся" in text
    assert "vk.cc/cM9uve" in text
    assert "<b>" not in text
    assert rendered.stats["char_len"] == len(text)
    assert rendered.stats["vk_wall"] is True


def test_wall_price_edits_when_can_edit(monkeypatch):
    settings = FakeSettings()
    api = FakeWallApi(_price_post(can_edit=1))
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.get_settings_service",
        lambda: settings,
    )
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.community_token",
        lambda: "token",
    )
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.vk_flood_until",
        lambda: None,
    )
    ok, detail = update_vk_wall_price_sync(api=api, text="NEW PRICE")
    assert ok, detail
    assert ("edit", 27470, "photo-129808251_457324073", "NEW PRICE") in api.calls
    assert not any(call[0] == "post" for call in api.calls)
    assert not any(call[0] == "delete" for call in api.calls)
    assert settings.wall["post_id"] == 27470


def test_wall_price_recreates_when_edit_window_closed(monkeypatch):
    settings = FakeSettings()
    api = FakeWallApi(_price_post(can_edit=0))
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.get_settings_service",
        lambda: settings,
    )
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.community_token",
        lambda: "token",
    )
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.vk_flood_until",
        lambda: None,
    )
    ok, detail = update_vk_wall_price_sync(api=api, text="NEW PRICE")
    assert ok, detail
    assert ("post", "photo-129808251_457324073", "NEW PRICE") in api.calls
    assert ("pin", 30001) in api.calls
    assert ("delete", 27470) in api.calls
    assert settings.wall["post_id"] == 30001
    assert settings.wall["photo_attachment"] == "photo-129808251_457324073"


def test_wall_price_dry_run_does_not_mutate(monkeypatch):
    settings = FakeSettings()
    api = FakeWallApi(_price_post(can_edit=1))
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.get_settings_service",
        lambda: settings,
    )
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.community_token",
        lambda: "token",
    )
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.vk_flood_until",
        lambda: None,
    )
    ok, detail = update_vk_wall_price_sync(api=api, text="NEW PRICE", dry_run=True)
    assert ok, detail
    assert "action=edit" in detail
    assert "post_id=27470" in detail
    assert not any(call[0] in {"edit", "post", "pin", "delete"} for call in api.calls)


def test_wall_price_skips_when_disabled(monkeypatch):
    settings = FakeSettings(enabled=False)
    api = FakeWallApi(_price_post(can_edit=1))
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.get_settings_service",
        lambda: settings,
    )
    ok, detail = update_vk_wall_price_sync(api=api, text="NEW PRICE")
    assert ok, detail
    assert "выключен" in detail
    assert api.calls == []
    assert settings.saved == []


def _raise_if_vk_used():
    raise AssertionError("VK token must not be used")


def test_disabled_wall_price_status_does_not_query_vk(monkeypatch):
    settings = FakeSettings(enabled=False)
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.get_settings_service",
        lambda: settings,
    )
    monkeypatch.setattr(
        "app.workers.vk.wall_price_updater.community_token",
        lambda: (_raise_if_vk_used()),
    )
    text = describe_vk_wall_price_status()
    assert "Автопрайс стены ВК: выкл" in text
    assert "приостановлено" in text


def test_reports_keyboard_has_vk_wall_price_toggle():
    on_kb = get_settings_reports_keyboard(vk_wall_price_enabled=True)
    off_kb = get_settings_reports_keyboard(vk_wall_price_enabled=False)
    on_texts = [btn.text for row in on_kb.inline_keyboard for btn in row]
    off_texts = [btn.text for row in off_kb.inline_keyboard for btn in row]
    callbacks = [btn.callback_data for row in on_kb.inline_keyboard for btn in row]
    assert "🟢 Автопрайс стены ВК" in on_texts
    assert "🔴 Автопрайс стены ВК" in off_texts
    assert "settings_toggle_vk_wall_price" in callbacks
