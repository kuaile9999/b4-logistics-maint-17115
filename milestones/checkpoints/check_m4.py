"""Milestone M4 checkpoint: R3 reversible reassign, atomic batch rollback, audit tamper checks."""
import hashlib, importlib, json, os, sys, tempfile, time
from pathlib import Path

t0 = time.monotonic()
root = Path(os.environ.get("FLEETMAINTAIN_TEST_ROOT", str(Path(__file__).resolve().parents[2] / "environment"))).resolve()
sys.path.insert(0, str(root))
db = importlib.import_module("app.db")
seed = importlib.import_module("app.seed_data")
carrier_cfg = importlib.import_module("app.carrier_cfg")
dispatch_svc = importlib.import_module("app.dispatch_svc")
audit_trail = importlib.import_module("app.audit_trail")

carrier_cfg.clear_cert_cache()
with tempfile.TemporaryDirectory() as td:
    conn = db.get_connection(Path(td) / "m4.db")
    db.init_schema(conn)
    seed.seed_database(conn)
    try:
        dispatch_svc.batch_reassign_routes(
            conn, [("RT-001", "VEH-STD-2", "ok"), ("RT-008", "VEH-STD-1", "bad")], "2026-06-05T00:00:00Z"
        )
        raise AssertionError("batch should have rolled back")
    except ValueError:
        pass
    assert dispatch_svc.get_route(conn, "RT-001")["vehicle_id"] == "VEH-STD-1"
    r = dispatch_svc.reassign_route(conn, "RT-001", "VEH-STD-2", "2026-06-05T01:00:00Z", "swap")
    dispatch_svc.reverse_reassignment(conn, r["reassign_id"], "2026-06-05T02:00:00Z")
    assert dispatch_svc.get_route(conn, "RT-001")["vehicle_id"] == "VEH-STD-1"
    assert audit_trail.verify_audit_chain(conn)["valid"] is True
    last = audit_trail.list_audit_logs(conn)[-1]
    fp = "a" * 64
    fe = hashlib.sha256(f"{fp}|{last['event_type']}|{last['entity_id']}|{last['actor']}|{last['payload_json']}|{last['created_at_utc']}".encode()).hexdigest()
    conn.execute("UPDATE audit_logs SET prev_hash=?, entry_hash=? WHERE seq=?", (fp, fe, last["seq"]))
    conn.commit()
    assert audit_trail.verify_audit_chain(conn)["valid"] is False
    conn.close()

print(json.dumps({"checkpoint": "m4", "passed": True, "duration_ms": int((time.monotonic() - t0) * 1000)}))
