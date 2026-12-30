"""Reference UTC-effective SLA penalty rules for FleetMaintain."""
from .audit_trail import append_audit_event
from .db import is_strict_int, normalize_utc, transaction


def list_sla_rules(conn, carrier_id=None):
    if carrier_id is not None:
        rows = conn.execute(
            "SELECT * FROM sla_rules WHERE carrier_id = ? ORDER BY effective_from_utc, rule_id",
            (carrier_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM sla_rules ORDER BY carrier_id, effective_from_utc, rule_id"
        ).fetchall()
    return [dict(r) for r in rows]


def add_sla_rule(
    conn,
    rule_id,
    carrier_id,
    grace_minutes,
    penalty_bps,
    effective_from_utc,
    actor="system",
):
    eff_norm = normalize_utc(effective_from_utc)
    if not is_strict_int(grace_minutes) or grace_minutes < 0:
        raise ValueError("grace_minutes must be a non-negative strict integer")
    if not is_strict_int(penalty_bps) or not (0 <= penalty_bps <= 10000):
        raise ValueError("penalty_bps must be a strict integer between 0 and 10000")
    with transaction(conn):
        carrier = conn.execute(
            "SELECT carrier_id FROM carriers WHERE carrier_id = ?", (carrier_id,)
        ).fetchone()
        if carrier is None:
            raise ValueError(f"carrier not found: {carrier_id}")
        conn.execute(
            """INSERT INTO sla_rules (
                rule_id, carrier_id, grace_minutes, penalty_bps, effective_from_utc, created_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?)""",
            (rule_id, carrier_id, grace_minutes, penalty_bps, eff_norm, eff_norm),
        )
        row = conn.execute("SELECT * FROM sla_rules WHERE rule_id = ?", (rule_id,)).fetchone()
        append_audit_event(
            conn,
            "sla_rule_added",
            rule_id,
            actor,
            {
                "carrier_id": carrier_id,
                "grace_minutes": grace_minutes,
                "penalty_bps": penalty_bps,
                "effective_from_utc": eff_norm,
            },
            at_utc=eff_norm,
        )
    return dict(row)


def get_applicable_sla_rule(conn, carrier_id, event_utc):
    event_norm = normalize_utc(event_utc)
    rows = conn.execute(
        "SELECT * FROM sla_rules WHERE carrier_id = ?",
        (carrier_id,),
    ).fetchall()
    eligible = []
    for row in rows:
        rule_eff = normalize_utc(row["effective_from_utc"])
        if rule_eff <= event_norm:
            eligible.append((rule_eff, row["rule_id"], dict(row)))
    if not eligible:
        return None
    eligible.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return eligible[0][2]
