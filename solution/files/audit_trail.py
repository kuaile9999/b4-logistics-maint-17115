"""Reference hash-chained audit trail for FleetMaintain."""
from datetime import datetime, timezone
import hashlib
import json

from .db import normalize_utc

GENESIS_HASH = "GENESIS"


def _compute_entry_hash(prev_hash, event_type, entity_id, actor, payload_json, created_at_utc):
    raw = f"{prev_hash}|{event_type}|{entity_id}|{actor}|{payload_json}|{created_at_utc}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def list_audit_logs(conn, entity_id=None):
    if entity_id is not None:
        rows = conn.execute(
            "SELECT * FROM audit_logs WHERE entity_id = ? ORDER BY seq ASC", (entity_id,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM audit_logs ORDER BY seq ASC").fetchall()
    return [dict(r) for r in rows]


def append_audit_event(conn, event_type, entity_id, actor, payload, at_utc=None):
    if at_utc is not None:
        created_at = normalize_utc(at_utc)
    else:
        created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    prev_row = conn.execute(
        "SELECT entry_hash FROM audit_logs ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    prev_hash = prev_row["entry_hash"] if prev_row else GENESIS_HASH
    entry_hash = _compute_entry_hash(
        prev_hash, event_type, entity_id, actor, payload_json, created_at
    )
    cur = conn.execute(
        """INSERT INTO audit_logs (
            event_type, entity_id, actor, payload_json, prev_hash, entry_hash, created_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (event_type, entity_id, actor, payload_json, prev_hash, entry_hash, created_at),
    )
    row = conn.execute("SELECT * FROM audit_logs WHERE seq = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def verify_audit_chain(conn):
    rows = conn.execute("SELECT * FROM audit_logs ORDER BY seq ASC").fetchall()
    expected_prev = GENESIS_HASH
    errors = []
    for row in rows:
        if row["prev_hash"] != expected_prev:
            errors.append(
                {
                    "seq": row["seq"],
                    "reason": "prev_hash_mismatch",
                    "expected_prev_hash": expected_prev,
                    "actual_prev_hash": row["prev_hash"],
                }
            )
        recomputed = _compute_entry_hash(
            row["prev_hash"],
            row["event_type"],
            row["entity_id"],
            row["actor"],
            row["payload_json"],
            row["created_at_utc"],
        )
        if row["entry_hash"] != recomputed:
            errors.append(
                {
                    "seq": row["seq"],
                    "reason": "entry_hash_mismatch",
                    "expected_entry_hash": recomputed,
                    "actual_entry_hash": row["entry_hash"],
                }
            )
        expected_prev = row["entry_hash"]
    return {"valid": len(errors) == 0, "checked": len(rows), "errors": errors}
