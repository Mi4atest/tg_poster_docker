"""Raw-SQL операции с кэшем кабинета Авито."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _json_param(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def load_cabinet_snapshot(db: Session) -> Optional[dict[str, Any]]:
    row = (
        db.execute(
            text(
                "SELECT id, payload, updated_at, fast_updated_at, slow_updated_at "
                "FROM avito_cabinet_snapshot WHERE id = 1 LIMIT 1"
            )
        )
        .mappings()
        .first()
    )
    if not row:
        return None
    payload = row["payload"] if isinstance(row["payload"], dict) else {}
    return {
        "payload": payload,
        "updated_at": row["updated_at"],
        "fast_updated_at": row["fast_updated_at"],
        "slow_updated_at": row["slow_updated_at"],
    }


def save_cabinet_snapshot(
    db: Session,
    payload: dict[str, Any],
    *,
    fast: bool = False,
    slow: bool = False,
) -> None:
    now = _utcnow()
    payload_json = _json_param(payload)
    existing = db.execute(
        text("SELECT id FROM avito_cabinet_snapshot WHERE id = 1 LIMIT 1")
    ).first()
    if existing:
        sets = ["payload = CAST(:payload AS json)", "updated_at = :now"]
        params: dict[str, Any] = {"payload": payload_json, "now": now}
        if fast:
            sets.append("fast_updated_at = :now")
        if slow:
            sets.append("slow_updated_at = :now")
        db.execute(
            text(f"UPDATE avito_cabinet_snapshot SET {', '.join(sets)} WHERE id = 1"),
            params,
        )
    else:
        db.execute(
            text(
                "INSERT INTO avito_cabinet_snapshot "
                "(id, payload, updated_at, fast_updated_at, slow_updated_at) "
                "VALUES (1, CAST(:payload AS json), :now, :fast_at, :slow_at)"
            ),
            {
                "payload": payload_json,
                "now": now,
                "fast_at": now if fast else None,
                "slow_at": now if slow else None,
            },
        )
    db.commit()


def upsert_item_stats_batch(db: Session, rows: list[dict[str, Any]]) -> None:
    """Обновить/вставить статистику по списку avito_item_id."""
    if not rows:
        return
    now = _utcnow()
    for row in rows:
        iid = int(row["avito_item_id"])
        params = {
            "iid": iid,
            "views": row.get("views_7d"),
            "favorites": row.get("favorites_7d"),
            "contacts": row.get("contacts_7d"),
            "spending": row.get("spending_7d_kop"),
            "bid": row.get("bid_penny"),
            "status": row.get("avito_status"),
            "now": now,
        }
        exists = db.execute(
            text(
                "SELECT avito_item_id FROM avito_item_stats "
                "WHERE avito_item_id = :iid LIMIT 1"
            ),
            {"iid": iid},
        ).first()
        if exists:
            sets = ["updated_at = :now"]
            if "views_7d" in row:
                sets.append("views_7d = :views")
            if "favorites_7d" in row:
                sets.append("favorites_7d = :favorites")
            if "contacts_7d" in row:
                sets.append("contacts_7d = :contacts")
            if "spending_7d_kop" in row:
                sets.append("spending_7d_kop = :spending")
            if "bid_penny" in row:
                sets.append("bid_penny = :bid")
            if "avito_status" in row:
                sets.append("avito_status = :status")
            db.execute(
                text(
                    f"UPDATE avito_item_stats SET {', '.join(sets)} "
                    "WHERE avito_item_id = :iid"
                ),
                params,
            )
        else:
            db.execute(
                text(
                    "INSERT INTO avito_item_stats ("
                    "avito_item_id, views_7d, favorites_7d, contacts_7d, "
                    "spending_7d_kop, bid_penny, avito_status, updated_at"
                    ") VALUES ("
                    ":iid, :views, :favorites, :contacts, :spending, :bid, :status, :now"
                    ")"
                ),
                params,
            )
    db.commit()


def set_item_price_error(db: Session, avito_item_id: int, error: Optional[str]) -> None:
    now = _utcnow()
    iid = int(avito_item_id)
    exists = db.execute(
        text(
            "SELECT avito_item_id FROM avito_item_stats "
            "WHERE avito_item_id = :iid LIMIT 1"
        ),
        {"iid": iid},
    ).first()
    err = (error or "").strip()[:255] or None
    if exists:
        db.execute(
            text(
                "UPDATE avito_item_stats SET last_price_error = :err, updated_at = :now "
                "WHERE avito_item_id = :iid"
            ),
            {"err": err, "now": now, "iid": iid},
        )
    else:
        db.execute(
            text(
                "INSERT INTO avito_item_stats (avito_item_id, last_price_error, updated_at) "
                "VALUES (:iid, :err, :now)"
            ),
            {"iid": iid, "err": err, "now": now},
        )
    db.commit()


def fetch_item_stats(db: Session, avito_item_id: int) -> Optional[dict[str, Any]]:
    row = (
        db.execute(
            text(
                "SELECT avito_item_id, views_7d, favorites_7d, contacts_7d, "
                "spending_7d_kop, bid_penny, avito_status, last_price_error, updated_at "
                "FROM avito_item_stats WHERE avito_item_id = :iid LIMIT 1"
            ),
            {"iid": int(avito_item_id)},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def fetch_item_stats_map(
    db: Session, item_ids: list[int]
) -> dict[int, dict[str, Any]]:
    if not item_ids:
        return {}
    rows = (
        db.execute(
            text(
                "SELECT avito_item_id, views_7d, favorites_7d, contacts_7d, "
                "spending_7d_kop, bid_penny, avito_status, last_price_error, updated_at "
                "FROM avito_item_stats WHERE avito_item_id = ANY(:ids)"
            ),
            {"ids": [int(x) for x in item_ids]},
        )
        .mappings()
        .all()
    )
    return {int(r["avito_item_id"]): dict(r) for r in rows}


def fetch_price_error_item_ids(db: Session) -> list[int]:
    rows = db.execute(
        text(
            "SELECT avito_item_id FROM avito_item_stats "
            "WHERE last_price_error IS NOT NULL AND BTRIM(last_price_error) <> ''"
        )
    ).all()
    return [int(r[0]) for r in rows]


def fetch_top_spend_zero_contacts(db: Session, limit: int = 10) -> list[dict[str, Any]]:
    rows = (
        db.execute(
            text(
                "SELECT avito_item_id, views_7d, favorites_7d, contacts_7d, "
                "spending_7d_kop, bid_penny, avito_status "
                "FROM avito_item_stats "
                "WHERE COALESCE(contacts_7d, 0) = 0 "
                "AND COALESCE(spending_7d_kop, 0) > 0 "
                "ORDER BY spending_7d_kop DESC NULLS LAST "
                "LIMIT :lim"
            ),
            {"lim": int(limit)},
        )
        .mappings()
        .all()
    )
    return [dict(r) for r in rows]
