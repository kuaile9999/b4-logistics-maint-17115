"""12-mutant validation harness for FleetMaintain (b4_logistics_maint_17115)."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

PKG_ROOT = Path(__file__).resolve().parent.parent

MUTANTS = [
    (
        "M01",
        "dispatch_svc.py",
        "hazmat gate bypass",
        'if requires_hazmat and not certs["hazmat_certified"]:',
        'if False and requires_hazmat and not certs["hazmat_certified"]:',
    ),
    (
        "M02",
        "billing_adj.py",
        "retroactive SLA mutates archive",
        'if row["status"] == "archived":',
        'if False and row["status"] == "archived":',
    ),
    (
        "M03",
        "dispatch_svc.py",
        "irreversible reassign",
        'if int(rec["reversed"]) == 1:',
        'if True:',
    ),
    (
        "M04",
        "audit_trail.py",
        "broken audit prev_hash",
        'if row["prev_hash"] != expected_prev:',
        'if False and row["prev_hash"] != expected_prev:',
    ),
    (
        "M05",
        "dispatch_svc.py",
        "v1 field break",
        'return dict(row) if row else None',
        'return {k: v for k, v in dict(row).items() if k != "freight_fee_cents"} if row else None',
    ),
    (
        "M06",
        "dispatch_svc.py",
        "concurrent over-capacity",
        'if int(veh["reserved_kg"]) + cargo_weight_kg > int(veh["max_capacity_kg"]):',
        'if False and int(veh["reserved_kg"]) + cargo_weight_kg > int(veh["max_capacity_kg"]):',
    ),
    (
        "M07",
        "db.py",
        "UTC cutoff skew",
        'return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")',
        'return dt.replace(tzinfo=None).strftime("%Y-%m-%dT%H:%M:%SZ")',
    ),
    (
        "M08",
        "dispatch_svc.py",
        "partial batch rollback leak",
        'def batch_reassign_routes(conn, operations, as_of_utc, actor="system"):\n    as_of_norm = normalize_utc(as_of_utc)\n    results = []\n    with transaction(conn):',
        'def batch_reassign_routes(conn, operations, as_of_utc, actor="system"):\n    as_of_norm = normalize_utc(as_of_utc)\n    results = []\n    if True:',
    ),
    (
        "M09",
        "dispatch_svc.py",
        "negative freight fee",
        'if not is_strict_int(freight_fee_cents) or freight_fee_cents <= 0:',
        'if False and (not is_strict_int(freight_fee_cents) or freight_fee_cents <= 0):',
    ),
    (
        "M10",
        "dispatch_svc.py",
        "invalid leg transition",
        'if new_status not in ALLOWED_LEG_TRANSITIONS.get(cur_status, set()):',
        'if False and new_status not in ALLOWED_LEG_TRANSITIONS.get(cur_status, set()):',
    ),
    (
        "M11",
        "carrier_cfg.py",
        "stale cert cache",
        '_CERT_CACHE.pop(vehicle_id, None)\n        _CACHE_DB_TAG.pop(vehicle_id, None)',
        'pass',
    ),
    (
        "M12",
        "audit_trail.py",
        "tampered audit hash",
        'if row["entry_hash"] != recomputed:',
        'if False and row["entry_hash"] != recomputed:',
    ),
]


def _run_suite(test_root):
    env = dict(**__import__("os").environ, FLEETMAINTAIN_TEST_ROOT=str(test_root))
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "discover", "-s", str(PKG_ROOT / "tests"), "-v"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    out = proc.stdout + "\n" + proc.stderr
    m = re.search(r"FAILED \((?:failures=(\d+))?(?:,\s*)?(?:errors=(\d+))?\)", out)
    failures = int(m.group(1)) if m and m.group(1) else 0
    errors = int(m.group(2)) if m and m.group(2) else 0
    killed_by = re.findall(r"^(?:FAIL|ERROR): (test_\d+_\w+)", out, re.MULTILINE)
    return proc.returncode, failures, errors, sorted(set(killed_by))


def main():
    results = []
    killed_count = 0
    for mid, filename, desc, old, new in MUTANTS:
        with tempfile.TemporaryDirectory() as td:
            app_dir = Path(td) / "app"
            shutil.copytree(PKG_ROOT / "environment" / "app", app_dir)
            for src in (PKG_ROOT / "solution" / "files").glob("*.py"):
                shutil.copy2(src, app_dir / src.name)
            target = app_dir / filename
            text = target.read_text(encoding="utf-8")
            if old not in text:
                raise RuntimeError(f"Mutant {mid} target snippet not found in {filename}")
            target.write_text(text.replace(old, new, 1), encoding="utf-8")
            rc, failures, errors, killed_by = _run_suite(td)
            killed = rc != 0
            if killed:
                killed_count += 1
            results.append(
                {
                    "id": mid,
                    "file": filename,
                    "description": desc,
                    "killed": killed,
                    "failures": failures,
                    "errors": errors,
                    "killed_by": killed_by,
                }
            )
            print(f"{mid} {filename:16s} ({desc:32s}) -> {'KILLED' if killed else 'SURVIVED'} ({len(killed_by)} tests)")

    summary = {
        "total": len(MUTANTS),
        "killed": killed_count,
        "kill_rate_pct": round(100.0 * killed_count / len(MUTANTS), 1),
        "mutants": results,
    }
    report_path = PKG_ROOT / "audit" / "mutation_report.json"
    report_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"MUTATION_SUMMARY: {killed_count}/{len(MUTANTS)} killed ({summary['kill_rate_pct']}%)")
    if killed_count != len(MUTANTS):
        sys.exit(1)


if __name__ == "__main__":
    main()
