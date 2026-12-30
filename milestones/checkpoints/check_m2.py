"""Milestone M2 checkpoint: R1 cert gates, cache invalidation, FSM, 12-thread lock."""
import importlib, json, os, sys, tempfile, threading, time
from pathlib import Path

t0 = time.monotonic()
root = Path(os.environ.get("FLEETMAINTAIN_TEST_ROOT", str(Path(__file__).resolve().parents[2] / "environment"))).resolve()
sys.path.insert(0, str(root))
db = importlib.import_module("app.db")
seed = importlib.import_module("app.seed_data")
carrier_cfg = importlib.import_module("app.carrier_cfg")
dispatch_svc = importlib.import_module("app.dispatch_svc")

carrier_cfg.clear_cert_cache()
with tempfile.TemporaryDirectory() as td:
    db_path = Path(td) / "m2.db"
    conn = db.get_connection(db_path)
    db.init_schema(conn)
    seed.seed_database(conn)
    assert carrier_cfg.get_vehicle_certs(conn, "VEH-HAZ-1")["hazmat_certified"] is True
    carrier_cfg.update_vehicle_certs(conn, "VEH-HAZ-1", False, False, "2027-06-30T23:59:59Z")
    assert carrier_cfg.get_vehicle_certs(conn, "VEH-HAZ-1")["hazmat_certified"] is False
    try:
        dispatch_svc.assign_route(conn, "RT-003", "VEH-HAZ-1", "2026-06-05T00:00:00Z")
        raise AssertionError("revoked hazmat cert should fail")
    except ValueError:
        pass
    for i in range(6):
        dispatch_svc.create_route(conn, f"RT-M2-{i}", "A", "B", 300, 5000)
    bar = threading.Barrier(6)
    ok = []
    def w(idx):
        tc = db.get_connection(db_path)
        try:
            bar.wait()
            dispatch_svc.assign_route(tc, f"RT-M2-{idx}", "VEH-STD-1", "2026-06-05T00:00:00Z")
            ok.append(idx)
        except ValueError:
            pass
        finally:
            tc.close()
    ts = [threading.Thread(target=w, args=(i,)) for i in range(6)]
    for t in ts: t.start()
    for t in ts: t.join()
    assert len(ok) == 2
    assert carrier_cfg.get_vehicle(conn, "VEH-STD-1")["reserved_kg"] == 900
    conn.close()

print(json.dumps({"checkpoint": "m2", "passed": True, "duration_ms": int((time.monotonic() - t0) * 1000)}))
