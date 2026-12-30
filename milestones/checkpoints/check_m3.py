"""Milestone M3 checkpoint: R2 UTC SLA cutoffs, immutable archives, half-up pennies."""
import importlib, json, os, sys, tempfile, time
from pathlib import Path

t0 = time.monotonic()
root = Path(os.environ.get("FLEETMAINTAIN_TEST_ROOT", str(Path(__file__).resolve().parents[2] / "environment"))).resolve()
sys.path.insert(0, str(root))
db = importlib.import_module("app.db")
seed = importlib.import_module("app.seed_data")
sla_rules = importlib.import_module("app.sla_rules")
billing_adj = importlib.import_module("app.billing_adj")

with tempfile.TemporaryDirectory() as td:
    conn = db.get_connection(Path(td) / "m3.db")
    db.init_schema(conn)
    seed.seed_database(conn)
    arc0 = billing_adj.get_invoice(conn, "INV-ARC-1")
    sla_rules.add_sla_rule(conn, "SLA-M3-RETRO", "CAR-ALPHA", 0, 5000, "2026-02-01T08:00:00+08:00")
    out = billing_adj.recalculate_carrier_invoices(conn, "CAR-ALPHA", "2026-06-05T00:00:00Z")
    assert "INV-ARC-1" in out["skipped_archived_ids"]
    assert billing_adj.get_invoice(conn, "INV-ARC-1") == arc0
    assert billing_adj.get_invoice(conn, "INV-DRF-1")["sla_penalty_cents"] == 1000
    assert sla_rules.get_applicable_sla_rule(conn, "CAR-ALPHA", "2026-01-31T23:59:59Z")["rule_id"] == "SLA-001"
    assert sla_rules.get_applicable_sla_rule(conn, "CAR-ALPHA", "2026-02-01T00:00:00Z")["rule_id"] == "SLA-M3-RETRO"
    conn.close()

print(json.dumps({"checkpoint": "m3", "passed": True, "duration_ms": int((time.monotonic() - t0) * 1000)}))
