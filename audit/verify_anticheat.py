"""Anti-cheat, Python 3.11 AST compatibility, secret scan, and multi-seed fuzz audit."""
import ast
import importlib
import json
from pathlib import Path
import random
import re
import shutil
import sys
import tempfile

PKG_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_PATTERNS = [
    r"ghp_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    r"cph_[A-Za-z0-9]{20,}",
    r"/data/user/0/",
    r"13581818640",
    r"RouteRecover",
    r"16956",
    r"小鱼破甲",
]


def check_solution_isolation():
    dockerfile = (PKG_ROOT / "environment" / "Dockerfile").read_text(encoding="utf-8")
    copies_solution = bool(re.search(r"^\s*(COPY|ADD)\s+.*(solution|tests)", dockerfile, re.MULTILINE | re.IGNORECASE))
    env_app = PKG_ROOT / "environment" / "app"
    solve_artifacts = any("ref_app" in p.name or "solve.sh" in p.name for p in env_app.rglob("*"))
    baseline_dispatch = (env_app / "dispatch_svc.py").read_text(encoding="utf-8")
    baseline_is_unsolved = "NotImplementedError" in baseline_dispatch
    return {
        "passed": (not copies_solution) and (not solve_artifacts) and baseline_is_unsolved,
        "dockerfile_copies_solution": copies_solution,
        "solve_artifacts_in_environment": solve_artifacts,
        "baseline_is_unsolved": baseline_is_unsolved,
    }


def check_python_311_ast():
    py_files = sorted(p for p in PKG_ROOT.rglob("*.py") if "__pycache__" not in p.parts)
    errors = []
    for pf in py_files:
        src = pf.read_text(encoding="utf-8")
        try:
            ast.parse(src, filename=str(pf.relative_to(PKG_ROOT)), feature_version=(3, 11))
        except SyntaxError as exc:
            errors.append({"file": str(pf.relative_to(PKG_ROOT)), "error": str(exc)})
    return {"passed": len(errors) == 0, "files_checked": len(py_files), "errors": errors}


def check_zero_secrets():
    hits = []
    self_path = Path(__file__).resolve()
    for p in sorted(PKG_ROOT.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or p.resolve() == self_path:
            continue
        if p.name in {"SHA256SUMS.txt", "anticheat_report.json"} or p.suffix in {".pyc", ".db"}:
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for pat in FORBIDDEN_PATTERNS:
            if re.search(pat, text):
                hits.append({"file": str(p.relative_to(PKG_ROOT)), "pattern": pat})
    return {"passed": len(hits) == 0, "hits": hits}


def check_dynamic_fuzz(seeds):
    with tempfile.TemporaryDirectory() as td:
        app_dir = Path(td) / "app"
        shutil.copytree(PKG_ROOT / "environment" / "app", app_dir)
        for src in (PKG_ROOT / "solution" / "files").glob("*.py"):
            shutil.copy2(src, app_dir / src.name)
        sys.path.insert(0, str(td))
        for m in list(sys.modules):
            if m == "app" or m.startswith("app."):
                del sys.modules[m]
        importlib.invalidate_caches()
        db = importlib.import_module("app.db")
        seed_mod = importlib.import_module("app.seed_data")
        carrier_cfg = importlib.import_module("app.carrier_cfg")
        dispatch_svc = importlib.import_module("app.dispatch_svc")
        sla_rules = importlib.import_module("app.sla_rules")
        billing_adj = importlib.import_module("app.billing_adj")
        audit_trail = importlib.import_module("app.audit_trail")

        for s in seeds:
            rng = random.Random(s)
            carrier_cfg.clear_cert_cache()
            conn = db.get_connection(Path(td) / f"fuzz_{s}.db")
            db.init_schema(conn)
            seed_mod.seed_database(conn)

            # Fuzz routes & half-up SLA calculation + conservation
            weight = rng.randint(20, 120)
            fee = rng.randint(1000, 99999)
            rid = f"RT-FZ-{s}"
            dispatch_svc.create_route(conn, rid, "X", "Y", weight, fee)
            v1_before = carrier_cfg.get_vehicle(conn, "VEH-STD-1")["reserved_kg"]
            v2_before = carrier_cfg.get_vehicle(conn, "VEH-STD-2")["reserved_kg"]
            dispatch_svc.assign_route(conn, rid, "VEH-STD-1", "2026-06-05T00:00:00Z")
            r = dispatch_svc.reassign_route(conn, rid, "VEH-STD-2", "2026-06-05T01:00:00Z", "fuzz swap")
            dispatch_svc.reverse_reassignment(conn, r["reassign_id"], "2026-06-05T02:00:00Z")
            assert carrier_cfg.get_vehicle(conn, "VEH-STD-1")["reserved_kg"] == v1_before + weight
            assert carrier_cfg.get_vehicle(conn, "VEH-STD-2")["reserved_kg"] == v2_before

            bps = rng.randint(100, 4000)
            sla_rules.add_sla_rule(conn, f"SLA-FZ-{s}", "CAR-ALPHA", 10, bps, "2026-05-05T00:00:00Z")
            arc_before = billing_adj.get_invoice(conn, "INV-ARC-1")
            billing_adj.recalculate_carrier_invoices(conn, "CAR-ALPHA", "2026-06-05T03:00:00Z")
            assert billing_adj.get_invoice(conn, "INV-ARC-1") == arc_before
            expected_pen = (10001 * bps * 2 + 10000) // 20000
            assert billing_adj.get_invoice(conn, "INV-DRF-1")["sla_penalty_cents"] == expected_pen
            assert audit_trail.verify_audit_chain(conn)["valid"] is True
            conn.close()
    return {"passed": True, "seeds": seeds}


def main():
    seeds = [101, 2026, 77777, 314159, 987654]
    report = {
        "solution_isolation": check_solution_isolation(),
        "python_311_ast_syntax": check_python_311_ast(),
        "zero_secrets_or_pii": check_zero_secrets(),
        "dynamic_multi_seed_fuzz": check_dynamic_fuzz(seeds),
    }
    report["overall_passed"] = all(section["passed"] for section in report.values())
    out = PKG_ROOT / "audit" / "anticheat_report.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not report["overall_passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
