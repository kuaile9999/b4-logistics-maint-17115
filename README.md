# FleetMaintain — Multi-Round Logistics Dispatch Maintenance (`b4_logistics_maint_17115`)

Original Harbor-format benchmark task for **ClawHunt Order `#17115`** (`B4 多轮需求演进的持续维护·物流调度·困难·#08102`): implements **3 coupled maintenance rounds** across 5 Python/SQLite modules (`carrier_cfg.py`, `dispatch_svc.py`, `sla_rules.py`, `billing_adj.py`, `audit_trail.py`, plus `db.py` & `seed_data.py`):
1. **Round 1 — Safety Gates & Concurrency**: hazmat/cold-chain certification gates, UTC expiry check, cert cache invalidation, strict-int positive cargo weight & freight fee, leg status FSM, 12-thread concurrent capacity locks, and legacy v1 route field parity.
2. **Round 2 — UTC SLA Rules & Immutable Archives**: UTC-effective carrier SLA penalty rules across explicit timezone offsets (`+08:00`/`-05:00`/`Z`), integer half-up penny math, and immutable archived invoices unaffected by retroactive SLA rules.
3. **Round 3 — Reversible Reassignments & Hash-Chained Audits**: reversible route reassignments, all-or-nothing atomic `batch_reassign_routes`, and SHA-256 hash-chained `audit_trail` detecting both forged `prev_hash` (even with recomputed `entry_hash`) and tampered payloads/`entry_hash`.

## Acceptance Criteria Mapping (AC 1–6)

| AC | Requirement | Files & Verified Result |
| :--- | :--- | :--- |
| **AC 1** | Reproducible Harbor package (spec, env, ref, tests) | `task.toml`, `instruction.md`, `environment/`, `solution/`, `tests/`, `ci/` |
| **AC 2** | Reference passes; empty/baseline fails | `audit/reference_test.log` (`40/40 OK`), `audit/baseline_test.log` (`8P / 32F+E`) |
| **AC 3** | Mutation testing validation | `audit/run_mutation_tests.py`, `audit/mutation_report.json` (`12/12 KILLED`) |
| **AC 4** | Milestones, DAG & checkpoints | `milestones/milestones.md`, `milestones/dependency_graph.md`, `milestones/checkpoints/check_m1..m5.py` (`5/5 PASS`), `milestones/run_metrics.json` |
| **AC 5** | Blind model trial & anti-cheat audit | `audit/model_trial_trace.md`, `audit/model_trial_grade.json` (`40/40 + 5/5`), `audit/verify_anticheat.py`, `audit/anticheat_report.json` (`overall_passed: true`, Python 3.11 AST OK) |
| **AC 6** | Provenance & AI-training license | `LICENSE_AND_PROVENANCE.md`, `SHA256SUMS.txt` |

## One-Command Verification

```bash
# 1. Verify file integrity
sha256sum -c SHA256SUMS.txt

# 2. Confirm baseline v1 passes legacy checks (01-08) and fails evolution checks (09-40)
FLEETMAINTAIN_TEST_ROOT="$PWD/environment" python3 -B -m unittest discover -s tests -v

# 3. Apply reference solution to clean temp copy (40/40 PASS + M1-M5 PASS)
TMP="$(mktemp -d)" && cp -r environment/app "$TMP/app" && bash solution/solve.sh "$TMP/app"
FLEETMAINTAIN_TEST_ROOT="$TMP" python3 -B -m unittest discover -s tests -v
for i in 1 2 3 4 5; do FLEETMAINTAIN_TEST_ROOT="$TMP" python3 -B "milestones/checkpoints/check_m${i}.py"; done
rm -rf "$TMP"

# 4. Run 12-mutant validation, anti-cheat (+ Python 3.11 AST check), or Docker CI
python3 -B audit/run_mutation_tests.py
python3 -B audit/verify_anticheat.py
bash ci/verify_docker.sh
```

> Ready-to-enable GitHub Actions workflow template lives at `ci/github_actions_verify.yml` (kept under `ci/` because the publishing token carries `public_repo` without `workflow` scope). See `audit/ENVIRONMENT_NOTE.md` for honest host runtime disclosure.
