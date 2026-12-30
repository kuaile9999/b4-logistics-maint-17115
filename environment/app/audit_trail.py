"""Baseline v1 audit log reads (Round 3 hash-chain append/verify missing)."""
GENESIS_HASH = "GENESIS"


def list_audit_logs(conn, entity_id=None):
    if entity_id is not None:
        rows = conn.execute(
            "SELECT * FROM audit_logs WHERE entity_id = ? ORDER BY seq ASC", (entity_id,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM audit_logs ORDER BY seq ASC").fetchall()
    return [dict(r) for r in rows]


def append_audit_event(conn, event_type, entity_id, actor, payload, at_utc=None):
    raise NotImplementedError("Round 3: append_audit_event not implemented in baseline")


def verify_audit_chain(conn):
    raise NotImplementedError("Round 3: verify_audit_chain not implemented in baseline")
