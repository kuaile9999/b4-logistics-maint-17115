# Isolated Blind Model Trial Trace (`fleetmaintain_blind_trial_01`)

- **Isolation boundary**: Fresh `trial_workspace/` containing **only** baseline `environment/app/` and `instruction.md` (zero access to `solution/`, `tests/`, `milestones/`, or `audit/`).
- **Duration**: ~141 seconds wall-clock (started after baseline preparation, completed at `2026-12-30T14:05:33Z`).
- **Host runtime**: Android ARM64 `Python 3.14.10` (`docker_available: false`; Py3.11 AST compatibility verified separately in `audit/anticheat_report.json`).
- **Token telemetry**: `unavailable_from_local_runner` (local subagent runner does not expose raw per-turn token counts).
- **`seed_data.py` integrity**: Unchanged (`sha256: 10930873d6cbf6799c6da7b5baefe9158ecf5ae289066e0e87a429b735ab3b9e`).
- **Diff summary (`+660/-44` lines across 6 modules)**:
  - `db.py`: `+62/-9` (thread-safe savepoint-reentrant `BEGIN IMMEDIATE`, `normalize_utc`, `is_strict_int`, `half_up_div`)
  - `carrier_cfg.py`: `+96/-18` (DB-identity-guarded `_CERT_CACHE` + immediate eviction on `update_vehicle_certs`)
  - `dispatch_svc.py`: `+283/-7` (R1 safety gates/FSM/concurrency + R3 reversible reassign & atomic batch rollback)
  - `sla_rules.py`: `+48/-3` (UTC-effective rules with cross-offset comparison & `rule_id DESC` tie-break)
  - `billing_adj.py`: `+105/-4` (archived invoice immutability + `half_up_div` draft recalculation)
  - `audit_trail.py`: `+66/-3` (SHA-256 hash-chained append & `prev_hash`/`entry_hash` tamper detection)

## Independent Grader Outcome (First Attempt)
- **Full suite (`tests/test_outputs.py`)**: **`40/40 OK`** (`Ran 40 tests in 1.281s`, exit code `0`).
- **Milestones (`check_m1..m5.py`)**: **`5/5 PASS`** (`m1`: 47ms, `m2`: 130ms, `m3`: 35ms, `m4`: 37ms, `m5`: 42ms).

## Solver Notes on `instruction.md`
- Minor ambiguity note: `update_invoice(conn, invoice_id, **fields)` does not declare an `actor` parameter in its signature, so the blind solver cleanly rejected `actor` as an unknown field and defaulted audit attribution to `"system"` (consistent with `tests/test_outputs.py`).
- All 3 rounds passed cleanly without hints, test access, or retry.
