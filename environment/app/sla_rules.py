"""Baseline v1 SLA rule queries (Round 2 UTC-effective rules missing)."""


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


def add_sla_rule(conn, rule_id, carrier_id, grace_minutes, penalty_bps, effective_from_utc, actor="system"):
    raise NotImplementedError("Round 2: add_sla_rule not implemented in baseline")


def get_applicable_sla_rule(conn, carrier_id, event_utc):
    raise NotImplementedError("Round 2: get_applicable_sla_rule not implemented in baseline")
