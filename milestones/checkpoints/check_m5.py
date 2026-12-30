"""Milestone M5 checkpoint: coupled 3-round workflow & capacity/audit invariants."""
import importlib, json, os, sys, tempfile, time
from pathlib import Path

t0 = time.monotonic()
root = Path(os.environ.get("FLEETMAINTAIN_TEST_ROOT", str(Path(__file__).resolve().parents[2] / "environment"))).resolve()
sys.path.insert(0, str(root))
db = importlib.import_module("app.db")
seed = importlib.import_module("app.seed_data")
carrier_cfg = importlib.import_module("app.carrier_cfg")
dispatch_svc = importlib.import_module("app.dispatch_svc")
sla_rules = importlib.import_module("app.sla_rules")
billing_adj = importlib.import_module("app.billing_adj")
audit_trail = importlib.import_module("app.audit_trail")

carrier_cfg.clear_cert_cache()
with tempfile.TemporaryDirectory() as td:
    conn = db.get_connection(Path(td) / "m5.db")
    db.init_schema(conn)
    seed.seed_database(conn)
    dispatch_svc.assign_route(conn, "RT-003", "VEH-HAZ-1", "2026-06-05T00:00:00Z")
    arc = billing_adj.get_invoice(conn, "INV-ARC-1")
    sla_rules.add_sla_rule(conn, "SLA-M5", "CAR-ALPHA", 0, 2500, "2026-01-20T00:00:00Z")
    billing_adj.recalculate_carrier_invoices(conn, "CAR-ALPHA", "2026-06-05T01:00:00Z")
    assert billing_adj.get_invoice(conn, "INV-ARC-1") == arc
    b = dispatch_svc.batch_reassign_routes(conn, [("RT-003", "VEH-DUAL-1", "move")], "2026-06-05T02:00:00Z")
    assert dispatch_svc.get_route(conn, "RT-003")["vehicle_id"] == "VEH-DUAL-1"
    dispatch_svc.reverse_reassignment(conn, b[0]["reassign_id"], "2026-06-05T03:00:00Z")
    assert dispatch_svc.get_route(conn, "RT-003")["vehicle_id"] == "VEH-HAZ-1"
    assert carrier_cfg.get_vehicle(conn, "VEH-HAZ-1")["reserved_kg"] == 400
    assert carrier_cfg.get_vehicle(conn, "VEH-DUAL-1")["reserved_kg"] == 100
    assert audit_trail.verify_audit_chain(conn)["valid"] is True
    conn.close()

print(json.dumps({"checkpoint": "m5", "passed": True, "duration_ms": int((time.monotonic() - t0) * 1000)}))
