"""Reference billing adjustment service with archived-invoice immutability and integer half-up math."""
from .audit_trail import append_audit_event
from .db import half_up_div, is_strict_int, normalize_utc, transaction
from .sla_rules import get_applicable_sla_rule

_UPDATABLE_FIELDS = {"base_fee_cents", "delay_minutes", "delivered_at_utc"}


def get_invoice(conn, invoice_id):
    row = conn.execute("SELECT * FROM invoices WHERE invoice_id = ?", (invoice_id,)).fetchone()
    return dict(row) if row else None


def list_invoices(conn, carrier_id=None, status=None):
    clauses = []
    params = []
    if carrier_id is not None:
        clauses.append("carrier_id = ?")
        params.append(carrier_id)
    if status is not None:
        clauses.append("status = ?")
        params.append(status)
    sql = "SELECT * FROM invoices"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY invoice_id"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def archive_invoice(conn, invoice_id, archived_at_utc, actor="system"):
    archived_norm = normalize_utc(archived_at_utc)
    with transaction(conn):
        inv = get_invoice(conn, invoice_id)
        if inv is None:
            raise ValueError(f"invoice not found: {invoice_id}")
        if inv["status"] == "archived":
            raise ValueError(f"invoice already archived: {invoice_id}")
        conn.execute(
            "UPDATE invoices SET status = 'archived', archived_at_utc = ? WHERE invoice_id = ?",
            (archived_norm, invoice_id),
        )
        updated = get_invoice(conn, invoice_id)
        append_audit_event(
            conn,
            "invoice_archived",
            invoice_id,
            actor,
            {"archived_at_utc": archived_norm, "net_fee_cents": updated["net_fee_cents"]},
            at_utc=archived_norm,
        )
    return updated


def update_invoice(conn, invoice_id, actor="system", **fields):
    unknown = set(fields.keys()) - _UPDATABLE_FIELDS
    if unknown:
        raise ValueError(f"unsupported invoice fields: {sorted(unknown)}")
    with transaction(conn):
        inv = get_invoice(conn, invoice_id)
        if inv is None:
            raise ValueError(f"invoice not found: {invoice_id}")
        if inv["status"] == "archived":
            raise ValueError(f"archived invoice is immutable: {invoice_id}")
        sets = []
        params = []
        applied = {}
        if "base_fee_cents" in fields:
            val = fields["base_fee_cents"]
            if not is_strict_int(val) or val <= 0:
                raise ValueError("base_fee_cents must be a positive strict integer")
            sets.append("base_fee_cents = ?")
            params.append(val)
            applied["base_fee_cents"] = val
        if "delay_minutes" in fields:
            val = fields["delay_minutes"]
            if not is_strict_int(val) or val < 0:
                raise ValueError("delay_minutes must be a non-negative strict integer")
            sets.append("delay_minutes = ?")
            params.append(val)
            applied["delay_minutes"] = val
        if "delivered_at_utc" in fields:
            val = normalize_utc(fields["delivered_at_utc"])
            sets.append("delivered_at_utc = ?")
            params.append(val)
            applied["delivered_at_utc"] = val
        if sets:
            params.append(invoice_id)
            conn.execute(f"UPDATE invoices SET {', '.join(sets)} WHERE invoice_id = ?", params)
            append_audit_event(conn, "invoice_updated", invoice_id, actor, applied)
        updated = get_invoice(conn, invoice_id)
    return updated


def recalculate_carrier_invoices(conn, carrier_id, as_of_utc, actor="system"):
    as_of_norm = normalize_utc(as_of_utc)
    updated_ids = []
    skipped_archived_ids = []
    with transaction(conn):
        carrier = conn.execute(
            "SELECT carrier_id FROM carriers WHERE carrier_id = ?", (carrier_id,)
        ).fetchone()
        if carrier is None:
            raise ValueError(f"carrier not found: {carrier_id}")
        rows = conn.execute(
            "SELECT * FROM invoices WHERE carrier_id = ? ORDER BY invoice_id ASC",
            (carrier_id,),
        ).fetchall()
        for row in rows:
            if row["status"] == "archived":
                skipped_archived_ids.append(row["invoice_id"])
                continue
            rule = get_applicable_sla_rule(conn, carrier_id, row["delivered_at_utc"])
            base_fee = int(row["base_fee_cents"])
            if rule is not None and int(row["delay_minutes"]) > int(rule["grace_minutes"]):
                penalty = half_up_div(base_fee * int(rule["penalty_bps"]), 10000)
                applied_rule_id = rule["rule_id"]
            else:
                penalty = 0
                applied_rule_id = rule["rule_id"] if rule is not None else None
            net_fee = max(0, base_fee - penalty)
            conn.execute(
                """UPDATE invoices
                   SET sla_penalty_cents = ?, net_fee_cents = ?, applied_rule_id = ?, billed_at_utc = ?
                   WHERE invoice_id = ?""",
                (penalty, net_fee, applied_rule_id, as_of_norm, row["invoice_id"]),
            )
            updated_ids.append(row["invoice_id"])
        append_audit_event(
            conn,
            "carrier_invoices_recalculated",
            carrier_id,
            actor,
            {"updated_ids": updated_ids, "skipped_archived_ids": skipped_archived_ids},
            at_utc=as_of_norm,
        )
    return {
        "carrier_id": carrier_id,
        "updated_ids": updated_ids,
        "skipped_archived_ids": skipped_archived_ids,
        "as_of_utc": as_of_norm,
    }
