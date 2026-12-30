"""Baseline v1 billing reads (Round 2 archive immutability & recalculation missing)."""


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
    raise NotImplementedError("Round 2: archive_invoice not implemented in baseline")


def update_invoice(conn, invoice_id, **fields):
    raise NotImplementedError("Round 2: update_invoice not implemented in baseline")


def recalculate_carrier_invoices(conn, carrier_id, as_of_utc, actor="system"):
    raise NotImplementedError("Round 2: recalculate_carrier_invoices not implemented in baseline")
