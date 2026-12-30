"""Milestone M1 checkpoint: schema, v1 parity, UTC normalization, strict-int, half-up math."""
import importlib, json, os, sys, tempfile, time
from pathlib import Path

t0 = time.monotonic()
root = Path(os.environ.get("FLEETMAINTAIN_TEST_ROOT", str(Path(__file__).resolve().parents[2] / "environment"))).resolve()
sys.path.insert(0, str(root))
db = importlib.import_module("app.db")
seed = importlib.import_module("app.seed_data")
carrier_cfg = importlib.import_module("app.carrier_cfg")
dispatch_svc = importlib.import_module("app.dispatch_svc")

with tempfile.TemporaryDirectory() as td:
    conn = db.get_connection(Path(td) / "m1.db")
    db.init_schema(conn)
    seed.seed_database(conn)
    assert carrier_cfg.get_carrier(conn, "CAR-ALPHA")["active"] == 1
    assert len(dispatch_svc.list_routes(conn)) == 12
    assert db.normalize_utc("2026-06-01T08:00:00+08:00") == "2026-06-01T00:00:00Z"
    assert db.is_strict_int(10) and not db.is_strict_int(True)
    assert db.half_up_div(10005, 10) == 1001
    try:
        db.normalize_utc("2026-06-01T00:00:00")
        raise AssertionError("naive timestamp should raise")
    except ValueError:
        pass
    conn.close()

print(json.dumps({"checkpoint": "m1", "passed": True, "duration_ms": int((time.monotonic() - t0) * 1000)}))
