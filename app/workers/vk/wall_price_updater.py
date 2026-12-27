"""Автопрайс на стене группы ВК: правка закрепа 7 дней, затем новый пост."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Protocol, Tuple

from vk_api.exceptions import ApiError

from app.services.settings_service import get_settings_service
from app.utils.vk_api_guard import after_vk_error, before_vk_call
from app.utils.vk_channel_price_formatter import build_vk_wall_price
from app.utils.vk_client import community_token, get_community_vk_session, resolved_vk_group_id_int
from app.utils.vk_flood_gate import blocked_detail as vk_flood_detail
from app.utils.vk_flood_gate import flood_until as vk_flood_until

logger = logging.getLogger(__name__)

MSK = timezone(timedelta(hours=3))
EDIT_WINDOW = timedelta(days=7)
PRICE_MARKERS = ("актуальный прайс",)


class WallPriceApi(Protocol):
    def get_by_id(self, post_id: int) -> Optional[Dict[str, Any]]:
        ...

    def find_pinned_price_post(self) -> Optional[Dict[str, Any]]:
        ...

    def edit(self, post_id: int, message: str, attachments: str) -> None:
        ...

    def post(self, message: str, attachments: str) -> int:
        ...

    def pin(self, post_id: int) -> None:
        ...

    def delete(self, post_id: int) -> None:
        ...


def photo_attachment_from_post(item: Optional[Dict[str, Any]]) -> Optional[str]:
    if not item:
        return None
    for att in item.get("attachments") or []:
        if att.get("type") == "photo" and att.get("photo"):
            photo = att["photo"]
            owner_id = photo.get("owner_id")
            photo_id = photo.get("id")
            if owner_id is not None and photo_id is not None:
                return f"photo{owner_id}_{photo_id}"
    return None


def post_looks_like_price(item: Optional[Dict[str, Any]]) -> bool:
    text = str((item or {}).get("text") or "").lower()
    return any(marker in text for marker in PRICE_MARKERS)


def can_edit_post(item: Optional[Dict[str, Any]]) -> bool:
    return bool(item) and int(item.get("can_edit") or 0) == 1


def edit_window_ends_at(item: Optional[Dict[str, Any]]) -> Optional[datetime]:
    if not item or not item.get("date"):
        return None
    return datetime.fromtimestamp(int(item["date"]), tz=MSK) + EDIT_WINDOW


def _normalize_wall_items(resp: Any) -> list:
    if isinstance(resp, list):
        return resp
    if isinstance(resp, dict):
        return list(resp.get("items") or [])
    return []


class VkWallPriceApi:
    def __init__(self, group_id: Optional[int] = None):
        self.group_id = int(group_id or resolved_vk_group_id_int())
        self.owner_id = -self.group_id

    def _vk(self):
        return get_community_vk_session().get_api()

    def _call(self, label: str, fn):
        before_vk_call(label)
        try:
            return fn()
        except Exception as exc:
            after_vk_error(exc, label)
            raise

    def get_by_id(self, post_id: int) -> Optional[Dict[str, Any]]:
        resp = self._call(
            "wall.getById",
            lambda: self._vk().wall.getById(posts=f"{self.owner_id}_{int(post_id)}"),
        )
        items = _normalize_wall_items(resp)
        return items[0] if items else None

    def find_pinned_price_post(self) -> Optional[Dict[str, Any]]:
        resp = self._call(
            "wall.get",
            lambda: self._vk().wall.get(owner_id=self.owner_id, count=10, filter="owner"),
        )
        items = _normalize_wall_items(resp)
        for item in items:
            if item.get("is_pinned") and post_looks_like_price(item):
                return item
        for item in items:
            if post_looks_like_price(item):
                return item
        return None

    def edit(self, post_id: int, message: str, attachments: str) -> None:
        params = {
            "owner_id": self.owner_id,
            "post_id": int(post_id),
            "message": message,
        }
        if attachments:
            params["attachments"] = attachments
        self._call("wall.edit", lambda: self._vk().wall.edit(**params))

    def post(self, message: str, attachments: str) -> int:
        params = {
            "owner_id": self.owner_id,
            "from_group": 1,
            "message": message,
        }
        if attachments:
            params["attachments"] = attachments
        resp = self._call("wall.post", lambda: self._vk().wall.post(**params))
        if isinstance(resp, dict) and resp.get("post_id"):
            return int(resp["post_id"])
        if isinstance(resp, int):
            return int(resp)
        raise RuntimeError(f"wall.post вернул {resp!r}")

    def pin(self, post_id: int) -> None:
        self._call(
            "wall.pin",
            lambda: self._vk().wall.pin(owner_id=self.owner_id, post_id=int(post_id)),
        )

    def delete(self, post_id: int) -> None:
        self._call(
            "wall.delete",
            lambda: self._vk().wall.delete(owner_id=self.owner_id, post_id=int(post_id)),
        )


def _save_binding(*, post_id: int, photo_attachment: Optional[str]) -> None:
    get_settings_service().set_vk_wall_price_binding(
        post_id=post_id,
        photo_attachment=photo_attachment or "",
    )


def _resolve_current_post(api: WallPriceApi, post_id: Optional[int]) -> Optional[Dict[str, Any]]:
    if post_id:
        item = api.get_by_id(int(post_id))
        if item:
            return item
    return api.find_pinned_price_post()


def update_vk_wall_price_sync(
    *,
    dry_run: bool = False,
    api: Optional[WallPriceApi] = None,
    text: Optional[str] = None,
) -> Tuple[bool, str]:
    cfg = get_settings_service().get_vk_wall_price_config()
    if not cfg.get("enabled", True):
        return True, "автопрайс стены ВК выключен"

    if not community_token() and api is None:
        return False, "VK token не задан"
    if vk_flood_until() and api is None:
        return False, vk_flood_detail()

    rendered_text = text
    stats: Dict[str, Any] = {}
    if rendered_text is None:
        price_cfg = get_settings_service().get_vk_channel_price_config()
        rendered = build_vk_wall_price(
            marker_in_stock=price_cfg.get("marker_in_stock"),
            marker_on_order=price_cfg.get("marker_on_order"),
            footer=cfg.get("footer"),
        )
        rendered_text = rendered.text
        stats = dict(rendered.stats or {})
    if not (rendered_text or "").strip():
        return False, "пустой текст прайса стены ВК"

    client = api or VkWallPriceApi()
    current = _resolve_current_post(client, cfg.get("post_id"))
    photo = (
        photo_attachment_from_post(current)
        or (cfg.get("photo_attachment") or "")
    )
    current_id = int(current["id"]) if current and current.get("id") else None
    editable = can_edit_post(current)
    if not current_id and not cfg.get("post_id"):
        return False, "закреплённый прайс стены ВК не найден"

    if dry_run:
        action = "edit" if editable else "recreate"
        ends = edit_window_ends_at(current)
        ends_s = ends.strftime("%d.%m.%Y %H:%M") if ends else "—"
        return True, (
            f"dry-run action={action} post_id={current_id} can_edit={int(editable)} "
            f"photo={photo or '—'} len={len(rendered_text)} window_end={ends_s}"
        )

    try:
        if current_id and editable:
            client.edit(current_id, rendered_text, photo)
            if not current.get("is_pinned"):
                client.pin(current_id)
            _save_binding(post_id=current_id, photo_attachment=photo)
            return True, (
                f"edited post_id={current_id} photo={photo or '—'} "
                f"len={stats.get('char_len') or len(rendered_text)}"
            )

        new_id = client.post(rendered_text, photo)
        client.pin(new_id)
        _save_binding(post_id=new_id, photo_attachment=photo)
        deleted = None
        if current_id and current_id != new_id:
            try:
                client.delete(current_id)
                deleted = current_id
            except Exception as exc:
                logger.warning("VK wall price: failed to delete old post %s: %s", current_id, exc)
                return True, (
                    f"created post_id={new_id}, pin ok, delete old {current_id} failed: {exc}"
                )
        return True, (
            f"created post_id={new_id} photo={photo or '—'} deleted={deleted} "
            f"len={stats.get('char_len') or len(rendered_text)}"
        )
    except ApiError as exc:
        logger.exception("VK wall price update failed")
        return False, f"VK API error {getattr(exc, 'code', '?')}: {exc}"
    except Exception as exc:
        logger.exception("VK wall price update failed")
        return False, str(exc)


async def update_vk_wall_price(*, dry_run: bool = False) -> Tuple[bool, str]:
    return await asyncio.to_thread(update_vk_wall_price_sync, dry_run=dry_run)


def describe_vk_wall_price_status() -> str:
    cfg = get_settings_service().get_vk_wall_price_config()
    enabled = bool(cfg.get("enabled", True))
    post_id = cfg.get("post_id")
    photo = cfg.get("photo_attachment") or "не задано"
    lines = [
        f"Автопрайс стены ВК: {'вкл' if enabled else 'выкл'}",
        f"ID поста: {post_id or 'определится по закрепу'}",
        f"Фото: {photo}",
    ]
    if not enabled:
        lines.append("Обновление стены приостановлено. Пост можно удалить вручную.")
        return "\n".join(lines)
    if not community_token():
        lines.append("Статус: токен ВК не задан")
        return "\n".join(lines)
    try:
        api = VkWallPriceApi()
        current = _resolve_current_post(api, post_id)
        if not current:
            lines.append("Статус: закреплённый прайс не найден")
            return "\n".join(lines)
        editable = can_edit_post(current)
        ends = edit_window_ends_at(current)
        ends_s = ends.strftime("%d.%m.%Y %H:%M") if ends else "—"
        live_photo = photo_attachment_from_post(current) or photo
        lines[1] = f"ID поста: {current.get('id')}"
        lines[2] = f"Фото: {live_photo}"
        lines.append(
            "Правка: можно до " + ends_s if editable else "Правка: окно 7 дней закрыто, будет новый пост"
        )
    except Exception as exc:
        lines.append(f"Статус: не удалось проверить стену ({exc})")
    return "\n".join(lines)
