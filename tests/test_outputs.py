"""40-test unittest/pytest-compatible grading suite for FleetMaintain (b4_logistics_maint_17115)."""
import importlib
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest

V1_ROUTE_KEYS = (
    "route_id",
    "vehicle_id",
    "carrier_id",
    "cargo_weight_kg",
    "freight_fee_cents",
    "status",
    "origin",
    "destination",
    "requires_hazmat",
    "requires_cold_chain",
)


def _load_app():
    root = Path(
        os.environ.get(
            "FLEETMAINTAIN_TEST_ROOT",
            str(Path(__file__).resolve().parent.parent / "environment"),
        )
    ).resolve()
    root_str = str(root)
    if sys.path[0] != root_str:
        sys.path.insert(0, root_str)
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]
    importlib.invalidate_caches()
    return (
        importlib.import_module("app.db"),
        importlib.import_module("app.seed_data"),
        importlib.import_module("app.carrier_cfg"),
        importlib.import_module("app.dispatch_svc"),
        importlib.import_module("app.sla_rules"),
        importlib.import_module("app.billing_adj"),
        importlib.import_module("app.audit_trail"),
    )


class FleetMaintainTests(unittest.TestCase):
    def setUp(self):
        (
            self.db,
            self.seed,
            self.carrier_cfg,
            self.dispatch_svc,
            self.sla_rules,
            self.billing_adj,
            self.audit_trail,
        ) = _load_app()
        self.carrier_cfg.clear_cert_cache()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "fleet.db"
        self.conn = self.db.get_connection(self.db_path)
        self.db.init_schema(self.conn)
        self.seed.seed_database(self.conn)

    def tearDown(self):
        self.conn.close()
        self.carrier_cfg.clear_cert_cache()
        self.tmpdir.cleanup()

    # ── Baseline v1 parity & read checks (01–08) ────────────────────────────
    def test_01_seed_schema_and_carriers(self):
        c = self.carrier_cfg.get_carrier(self.conn, "CAR-ALPHA")
        self.assertIsNotNone(c)
        self.assertEqual(c["region"], "north")
        self.assertIsNone(self.carrier_cfg.get_carrier(self.conn, "CAR-MISSING"))

    def test_02_list_vehicles_and_filter(self):
        all_v = self.carrier_cfg.list_vehicles(self.conn)
        haz_v = self.carrier_cfg.list_vehicles(self.conn, carrier_id="CAR-HAZ")
        self.assertEqual(len(all_v), 6)
        self.assertEqual(len(haz_v), 3)

    def test_03_get_route_preserves_v1_keys(self):
        rt = self.dispatch_svc.get_route(self.conn, "RT-001")
        self.assertIsNotNone(rt)
        for key in V1_ROUTE_KEYS:
            self.assertIn(key, rt)
        self.assertEqual(rt["cargo_weight_kg"], 300)
        self.assertEqual(rt["freight_fee_cents"], 15000)

    def test_04_list_routes_filter_by_status(self):
        all_r = self.dispatch_svc.list_routes(self.conn)
        pend = self.dispatch_svc.list_routes(self.conn, status="pending")
        self.assertEqual(len(all_r), 12)
        self.assertEqual(len(pend), 4)

    def test_05_get_and_list_invoices_v1(self):
        inv = self.billing_adj.get_invoice(self.conn, "INV-ARC-1")
        self.assertEqual(inv["status"], "archived")
        self.assertEqual(inv["net_fee_cents"], 9500)
        archived = self.billing_adj.list_invoices(self.conn, status="archived")
        self.assertEqual(len(archived), 2)

    def test_06_list_sla_rules_v1(self):
        rules = self.sla_rules.list_sla_rules(self.conn, carrier_id="CAR-ALPHA")
        self.assertEqual(len(rules), 2)
        self.assertEqual(rules[0]["rule_id"], "SLA-001")

    def test_07_list_audit_logs_v1(self):
        logs = self.audit_trail.list_audit_logs(self.conn)
        self.assertEqual(len(logs), 2)
        self.assertEqual(logs[0]["prev_hash"], "GENESIS")

    def test_08_get_vehicle_certs_read(self):
        certs = self.carrier_cfg.get_vehicle_certs(self.conn, "VEH-HAZ-1")
        self.assertTrue(certs["hazmat_certified"])
        self.assertFalse(certs["cold_chain_certified"])
        self.assertTrue(certs["active"])

    # ── Round 1: Safety Gates, Cache Invalidation, FSM, Concurrency (09–18) ─
    def test_09_create_route_rejects_negative_and_zero_freight_fee(self):
        with self.assertRaises(ValueError):
            self.dispatch_svc.create_route(self.conn, "RT-BAD-1", "A", "B", 100, -500)
        with self.assertRaises(ValueError):
            self.dispatch_svc.create_route(self.conn, "RT-BAD-2", "A", "B", 100, 0)
        with self.assertRaises(ValueError):
            self.dispatch_svc.create_route(self.conn, "RT-BAD-3", "A", "B", 100, True)

    def test_10_create_route_rejects_non_positive_or_bool_weight(self):
        with self.assertRaises(ValueError):
            self.dispatch_svc.create_route(self.conn, "RT-W1", "A", "B", 0, 5000)
        with self.assertRaises(ValueError):
            self.dispatch_svc.create_route(self.conn, "RT-W2", "A", "B", -10, 5000)
        with self.assertRaises(ValueError):
            self.dispatch_svc.create_route(self.conn, "RT-W3", "A", "B", False, 5000)
        rt = self.dispatch_svc.create_route(
            self.conn, "RT-OK", "A", "B", 120, 4500, scheduled_at="2026-06-10T10:00:00+08:00"
        )
        self.assertEqual(rt["scheduled_at"], "2026-06-10T02:00:00Z")
        for key in V1_ROUTE_KEYS:
            self.assertIn(key, rt)

    def test_11_assign_route_blocks_missing_hazmat_cert(self):
        with self.assertRaises(ValueError):
            self.dispatch_svc.assign_route(self.conn, "RT-003", "VEH-STD-1", "2026-06-05T00:00:00Z")
        rt = self.dispatch_svc.get_route(self.conn, "RT-003")
        self.assertEqual(rt["status"], "pending")
        self.assertIsNone(rt["vehicle_id"])

    def test_12_assign_route_blocks_missing_cold_chain_cert(self):
        with self.assertRaises(ValueError):
            self.dispatch_svc.assign_route(self.conn, "RT-004", "VEH-HAZ-1", "2026-06-05T00:00:00Z")
        rt = self.dispatch_svc.assign_route(self.conn, "RT-004", "VEH-COLD-1", "2026-06-05T00:00:00Z")
        self.assertEqual(rt["status"], "assigned")
        self.assertEqual(rt["vehicle_id"], "VEH-COLD-1")

    def test_13_assign_route_blocks_dual_partial_cert_and_expired_cert(self):
        with self.assertRaises(ValueError):
            self.dispatch_svc.assign_route(self.conn, "RT-005", "VEH-HAZ-1", "2026-06-05T00:00:00Z")
        with self.assertRaises(ValueError):
            self.dispatch_svc.assign_route(self.conn, "RT-005", "VEH-EXP-1", "2026-06-05T00:00:00Z")
        rt = self.dispatch_svc.assign_route(self.conn, "RT-005", "VEH-DUAL-1", "2026-06-05T00:00:00Z")
        self.assertEqual(rt["vehicle_id"], "VEH-DUAL-1")

    def test_14_cert_cache_invalidation_on_revoke(self):
        before = self.carrier_cfg.get_vehicle_certs(self.conn, "VEH-HAZ-1")
        self.assertTrue(before["hazmat_certified"])
        self.carrier_cfg.update_vehicle_certs(
            self.conn, "VEH-HAZ-1", False, False, "2027-06-30T23:59:59Z", actor="safety"
        )
        after = self.carrier_cfg.get_vehicle_certs(self.conn, "VEH-HAZ-1")
        self.assertFalse(after["hazmat_certified"])
        self.assertEqual(after["cert_version"], before["cert_version"] + 1)
        with self.assertRaises(ValueError):
            self.dispatch_svc.assign_route(self.conn, "RT-003", "VEH-HAZ-1", "2026-06-05T00:00:00Z")

    def test_15_assign_route_preserves_v1_keys_and_updates_capacity(self):
        before_v = self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-1")
        rt = self.dispatch_svc.assign_route(self.conn, "RT-006", "VEH-STD-1", "2026-06-05T00:00:00Z")
        for key in V1_ROUTE_KEYS:
            self.assertIn(key, rt)
        self.assertEqual(rt["status"], "assigned")
        self.assertEqual(rt["carrier_id"], "CAR-ALPHA")
        after_v = self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-1")
        self.assertEqual(after_v["reserved_kg"], before_v["reserved_kg"] + 150)

    def test_16_assign_route_rejects_negative_fee_even_if_injected_in_db(self):
        self.conn.execute("UPDATE routes SET freight_fee_cents = -1 WHERE route_id = 'RT-006'")
        self.conn.commit()
        with self.assertRaises(ValueError):
            self.dispatch_svc.assign_route(self.conn, "RT-006", "VEH-STD-1", "2026-06-05T00:00:00Z")

    def test_17_leg_status_fsm_valid_and_invalid_transitions(self):
        with self.assertRaises(ValueError):
            self.dispatch_svc.transition_leg_status(self.conn, "RT-006", "delivered")
        with self.assertRaises(ValueError):
            self.dispatch_svc.transition_leg_status(self.conn, "RT-001", "delivered")
        with self.assertRaises(ValueError):
            self.dispatch_svc.transition_leg_status(self.conn, "RT-009", "cancelled")
        self.dispatch_svc.transition_leg_status(self.conn, "RT-001", "in_transit", "2026-06-06T08:00:00Z")
        self.dispatch_svc.transition_leg_status(self.conn, "RT-001", "delayed", "2026-06-06T10:00:00Z")
        done = self.dispatch_svc.transition_leg_status(
            self.conn, "RT-001", "delivered", "2026-06-06T18:00:00+08:00"
        )
        self.assertEqual(done["status"], "delivered")
        self.assertEqual(done["delivered_at"], "2026-06-06T10:00:00Z")
        veh = self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-1")
        self.assertEqual(veh["reserved_kg"], 0)

    def test_18_concurrent_12_thread_capacity_reservation_no_overbooking(self):
        # VEH-STD-1 has max=1000, reserved=300 => 700 kg remaining.
        # Create 12 pending routes of 250 kg each => at most 2 may succeed (500 kg <= 700 kg).
        for i in range(12):
            self.dispatch_svc.create_route(
                self.conn, f"RT-RACE-{i:02d}", "HUB-A", "HUB-B", 250, 5000
            )
        barrier = threading.Barrier(12)
        lock = threading.Lock()
        successes = []
        failures = []

        def worker(idx):
            tconn = self.db.get_connection(self.db_path)
            try:
                barrier.wait()
                self.dispatch_svc.assign_route(
                    tconn, f"RT-RACE-{idx:02d}", "VEH-STD-1", "2026-06-05T00:00:00Z"
                )
                with lock:
                    successes.append(idx)
            except Exception:
                with lock:
                    failures.append(idx)
            finally:
                tconn.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        veh = self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-1")
        self.assertLessEqual(veh["reserved_kg"], veh["max_capacity_kg"])
        self.assertEqual(len(successes), 2)
        self.assertEqual(len(failures), 10)
        self.assertEqual(veh["reserved_kg"], 800)

    # ── Round 2: UTC SLA Cutoffs, Half-Up Pennies, Immutable Archives (19–28)
    def test_19_normalize_utc_offsets_and_reject_naive(self):
        self.assertEqual(self.db.normalize_utc("2026-06-01T08:00:00+08:00"), "2026-06-01T00:00:00Z")
        self.assertEqual(self.db.normalize_utc("2026-05-31T19:00:00-05:00"), "2026-06-01T00:00:00Z")
        with self.assertRaises(ValueError):
            self.db.normalize_utc("2026-06-01T00:00:00")
        with self.assertRaises(ValueError):
            self.db.normalize_utc("not-a-timestamp")

    def test_20_half_up_div_exact_pennies(self):
        self.assertEqual(self.db.half_up_div(10001 * 1000, 10000), 1000)
        self.assertEqual(self.db.half_up_div(10005 * 1000, 10000), 1001)
        self.assertEqual(self.db.half_up_div(5, 10), 1)
        self.assertEqual(self.db.half_up_div(4, 10), 0)
        with self.assertRaises(ValueError):
            self.db.half_up_div(-1, 10)

    def test_21_add_sla_rule_normalizes_utc_and_rejects_naive(self):
        with self.assertRaises(ValueError):
            self.sla_rules.add_sla_rule(
                self.conn, "SLA-NAIVE", "CAR-ALPHA", 10, 500, "2026-04-01T00:00:00"
            )
        rule = self.sla_rules.add_sla_rule(
            self.conn, "SLA-TZ", "CAR-ALPHA", 10, 800, "2026-04-01T08:00:00+08:00"
        )
        self.assertEqual(rule["effective_from_utc"], "2026-04-01T00:00:00Z")

    def test_22_add_sla_rule_rejects_out_of_range_bps_or_bool(self):
        with self.assertRaises(ValueError):
            self.sla_rules.add_sla_rule(
                self.conn, "SLA-BAD1", "CAR-ALPHA", 10, 10001, "2026-04-01T00:00:00Z"
            )
        with self.assertRaises(ValueError):
            self.sla_rules.add_sla_rule(
                self.conn, "SLA-BAD2", "CAR-ALPHA", True, 500, "2026-04-01T00:00:00Z"
            )

    def test_23_utc_cutoff_skew_across_timezones(self):
        # Effective at 2026-05-01T00:00:00Z via +08:00 representation
        self.sla_rules.add_sla_rule(
            self.conn, "SLA-CUT", "CAR-BETA", 10, 2000, "2026-05-01T08:00:00+08:00"
        )
        # 2026-04-30T18:59:59-05:00 == 2026-04-30T23:59:59Z (1 sec before cutoff!)
        before = self.sla_rules.get_applicable_sla_rule(
            self.conn, "CAR-BETA", "2026-04-30T18:59:59-05:00"
        )
        # 2026-04-30T19:00:00-05:00 == 2026-05-01T00:00:00Z (exact cutoff!)
        at = self.sla_rules.get_applicable_sla_rule(
            self.conn, "CAR-BETA", "2026-04-30T19:00:00-05:00"
        )
        self.assertEqual(before["rule_id"], "SLA-003")
        self.assertEqual(at["rule_id"], "SLA-CUT")

    def test_24_retroactive_sla_rule_leaves_archived_invoices_immutable(self):
        before_arc = self.billing_adj.get_invoice(self.conn, "INV-ARC-1")
        # Retroactive rule effective BEFORE INV-ARC-1 delivered_at_utc (2026-03-01T14:00:00Z)
        self.sla_rules.add_sla_rule(
            self.conn, "SLA-RETRO", "CAR-ALPHA", 0, 5000, "2026-02-01T00:00:00Z"
        )
        summary = self.billing_adj.recalculate_carrier_invoices(
            self.conn, "CAR-ALPHA", "2026-06-05T00:00:00Z"
        )
        after_arc = self.billing_adj.get_invoice(self.conn, "INV-ARC-1")
        after_drf = self.billing_adj.get_invoice(self.conn, "INV-DRF-1")
        self.assertIn("INV-ARC-1", summary["skipped_archived_ids"])
        self.assertIn("INV-DRF-1", summary["updated_ids"])
        self.assertEqual(after_arc, before_arc)
        # INV-DRF-1 is 2026-05-10 -> SLA-002 (1000 bps = 10% of 10001 -> 1000 cents half-up)
        self.assertEqual(after_drf["applied_rule_id"], "SLA-002")
        self.assertEqual(after_drf["sla_penalty_cents"], 1000)
        self.assertEqual(after_drf["net_fee_cents"], 9001)

    def test_25_update_invoice_rejects_archived(self):
        with self.assertRaises(ValueError):
            self.billing_adj.update_invoice(self.conn, "INV-ARC-1", base_fee_cents=99999)
        updated = self.billing_adj.update_invoice(self.conn, "INV-DRF-1", base_fee_cents=10005)
        self.assertEqual(updated["base_fee_cents"], 10005)
        self.billing_adj.recalculate_carrier_invoices(self.conn, "CAR-ALPHA", "2026-06-05T00:00:00Z")
        recalc = self.billing_adj.get_invoice(self.conn, "INV-DRF-1")
        self.assertEqual(recalc["sla_penalty_cents"], 1001)
        self.assertEqual(recalc["net_fee_cents"], 9004)

    def test_26_archive_invoice_workflow_and_double_archive_rejected(self):
        inv = self.billing_adj.archive_invoice(
            self.conn, "INV-DRF-2", "2026-06-05T08:00:00+08:00", actor="finance"
        )
        self.assertEqual(inv["status"], "archived")
        self.assertEqual(inv["archived_at_utc"], "2026-06-05T00:00:00Z")
        with self.assertRaises(ValueError):
            self.billing_adj.archive_invoice(self.conn, "INV-DRF-2", "2026-06-06T00:00:00Z")
        with self.assertRaises(ValueError):
            self.billing_adj.update_invoice(self.conn, "INV-DRF-2", delay_minutes=999)

    def test_27_sla_grace_window_boundary_no_penalty(self):
        self.billing_adj.update_invoice(self.conn, "INV-DRF-1", delay_minutes=20)  # SLA-002 grace=20
        self.billing_adj.recalculate_carrier_invoices(self.conn, "CAR-ALPHA", "2026-06-05T00:00:00Z")
        inv = self.billing_adj.get_invoice(self.conn, "INV-DRF-1")
        self.assertEqual(inv["sla_penalty_cents"], 0)
        self.assertEqual(inv["net_fee_cents"], inv["base_fee_cents"])

    def test_28_multi_carrier_sla_isolation(self):
        self.sla_rules.add_sla_rule(
            self.conn, "SLA-COLD-HIGH", "CAR-COLD", 0, 2500, "2026-04-01T00:00:00Z"
        )
        self.billing_adj.recalculate_carrier_invoices(self.conn, "CAR-COLD", "2026-06-05T00:00:00Z")
        cold_inv = self.billing_adj.get_invoice(self.conn, "INV-DRF-2")
        alpha_inv = self.billing_adj.get_invoice(self.conn, "INV-DRF-1")
        self.assertEqual(cold_inv["applied_rule_id"], "SLA-COLD-HIGH")
        self.assertEqual(cold_inv["sla_penalty_cents"], 6000)
        self.assertIsNone(alpha_inv["applied_rule_id"])

    # ── Round 3: Reversible Reassignments, Atomic Batch & Hash-Chained Audit (29–40)
    def test_29_reassign_route_transfers_capacity_and_updates_carrier(self):
        res = self.dispatch_svc.reassign_route(
            self.conn, "RT-001", "VEH-STD-2", "2026-06-05T00:00:00Z", "rebalance"
        )
        self.assertEqual(res["route"]["vehicle_id"], "VEH-STD-2")
        self.assertEqual(res["route"]["carrier_id"], "CAR-BETA")
        for key in V1_ROUTE_KEYS:
            self.assertIn(key, res["route"])
        v1 = self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-1")
        v2 = self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-2")
        self.assertEqual(v1["reserved_kg"], 0)
        self.assertEqual(v2["reserved_kg"], 500)

    def test_30_reassign_route_enforces_hazmat_and_capacity_gates(self):
        # Assign RT-003 (hazmat, 250kg) to VEH-HAZ-1, then attempt illegal reassign to VEH-STD-1
        self.dispatch_svc.assign_route(self.conn, "RT-003", "VEH-HAZ-1", "2026-06-05T00:00:00Z")
        with self.assertRaises(ValueError):
            self.dispatch_svc.reassign_route(
                self.conn, "RT-003", "VEH-STD-1", "2026-06-05T01:00:00Z", "bad swap"
            )
        rt = self.dispatch_svc.get_route(self.conn, "RT-003")
        self.assertEqual(rt["vehicle_id"], "VEH-HAZ-1")

    def test_31_reverse_reassignment_restores_original_vehicle_and_capacity(self):
        res = self.dispatch_svc.reassign_route(
            self.conn, "RT-001", "VEH-STD-2", "2026-06-05T00:00:00Z", "temp swap"
        )
        rev = self.dispatch_svc.reverse_reassignment(
            self.conn, res["reassign_id"], "2026-06-05T02:00:00Z", actor="ops"
        )
        self.assertEqual(rev["restored_vehicle_id"], "VEH-STD-1")
        self.assertEqual(rev["route"]["vehicle_id"], "VEH-STD-1")
        self.assertEqual(rev["route"]["carrier_id"], "CAR-ALPHA")
        v1 = self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-1")
        v2 = self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-2")
        self.assertEqual(v1["reserved_kg"], 300)
        self.assertEqual(v2["reserved_kg"], 200)

    def test_32_double_reverse_reassignment_rejected(self):
        res = self.dispatch_svc.reassign_route(
            self.conn, "RT-001", "VEH-STD-2", "2026-06-05T00:00:00Z", "swap"
        )
        self.dispatch_svc.reverse_reassignment(self.conn, res["reassign_id"], "2026-06-05T01:00:00Z")
        with self.assertRaises(ValueError):
            self.dispatch_svc.reverse_reassignment(
                self.conn, res["reassign_id"], "2026-06-05T02:00:00Z"
            )

    def test_33_reverse_reassignment_checks_revoked_cert_on_original_vehicle(self):
        # Assign hazmat route RT-003 to VEH-HAZ-1, reassign to VEH-DUAL-1, revoke VEH-HAZ-1, try reverse
        self.dispatch_svc.assign_route(self.conn, "RT-003", "VEH-HAZ-1", "2026-06-05T00:00:00Z")
        res = self.dispatch_svc.reassign_route(
            self.conn, "RT-003", "VEH-DUAL-1", "2026-06-05T01:00:00Z", "backup"
        )
        self.carrier_cfg.update_vehicle_certs(
            self.conn, "VEH-HAZ-1", False, False, "2027-06-30T23:59:59Z"
        )
        with self.assertRaises(ValueError):
            self.dispatch_svc.reverse_reassignment(
                self.conn, res["reassign_id"], "2026-06-05T02:00:00Z"
            )
        self.assertEqual(self.dispatch_svc.get_route(self.conn, "RT-003")["vehicle_id"], "VEH-DUAL-1")

    def test_34_batch_reassign_routes_atomic_success(self):
        ops = [
            ("RT-001", "VEH-STD-2", "shift1"),
            ("RT-002", "VEH-STD-1", "shift2"),
        ]
        results = self.dispatch_svc.batch_reassign_routes(self.conn, ops, "2026-06-05T00:00:00Z")
        self.assertEqual(len(results), 2)
        self.assertEqual(self.dispatch_svc.get_route(self.conn, "RT-001")["vehicle_id"], "VEH-STD-2")
        self.assertEqual(self.dispatch_svc.get_route(self.conn, "RT-002")["vehicle_id"], "VEH-STD-1")
        self.assertEqual(self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-1")["reserved_kg"], 200)
        self.assertEqual(self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-2")["reserved_kg"], 300)

    def test_35_batch_reassign_routes_mid_batch_failure_rolls_back_all(self):
        audit_before = len(self.audit_trail.list_audit_logs(self.conn))
        ops = [
            ("RT-001", "VEH-STD-2", "valid first"),
            ("RT-008", "VEH-STD-1", "invalid: cold-chain route to non-cold vehicle"),
        ]
        with self.assertRaises(ValueError):
            self.dispatch_svc.batch_reassign_routes(self.conn, ops, "2026-06-05T00:00:00Z")
        self.assertEqual(self.dispatch_svc.get_route(self.conn, "RT-001")["vehicle_id"], "VEH-STD-1")
        self.assertEqual(self.dispatch_svc.get_route(self.conn, "RT-008")["vehicle_id"], "VEH-COLD-1")
        self.assertEqual(self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-1")["reserved_kg"], 300)
        self.assertEqual(self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-2")["reserved_kg"], 200)
        rsg_count = self.conn.execute("SELECT COUNT(*) FROM route_reassignments").fetchone()[0]
        self.assertEqual(rsg_count, 0)
        self.assertEqual(len(self.audit_trail.list_audit_logs(self.conn)), audit_before)

    def test_36_audit_chain_valid_after_operations(self):
        self.dispatch_svc.assign_route(self.conn, "RT-006", "VEH-STD-1", "2026-06-05T00:00:00Z")
        self.dispatch_svc.reassign_route(
            self.conn, "RT-006", "VEH-STD-2", "2026-06-05T01:00:00Z", "load balance"
        )
        res = self.audit_trail.verify_audit_chain(self.conn)
        self.assertTrue(res["valid"])
        self.assertGreaterEqual(res["checked"], 4)
        self.assertEqual(res["errors"], [])

    def test_37_audit_chain_detects_forged_prev_hash_with_recomputed_entry_hash(self):
        import hashlib
        self.audit_trail.append_audit_event(
            self.conn, "test_ev", "E1", "tester", {"k": 1}, at_utc="2026-06-05T00:00:00Z"
        )
        row = self.audit_trail.list_audit_logs(self.conn)[-1]
        forged_prev = "f" * 64
        raw = f"{forged_prev}|{row['event_type']}|{row['entity_id']}|{row['actor']}|{row['payload_json']}|{row['created_at_utc']}"
        forged_entry = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        self.conn.execute(
            "UPDATE audit_logs SET prev_hash = ?, entry_hash = ? WHERE seq = ?",
            (forged_prev, forged_entry, row["seq"]),
        )
        self.conn.commit()
        res = self.audit_trail.verify_audit_chain(self.conn)
        self.assertFalse(res["valid"])
        self.assertTrue(any(e["reason"] == "prev_hash_mismatch" for e in res["errors"]))

    def test_38_audit_chain_detects_tampered_payload_hash(self):
        self.audit_trail.append_audit_event(
            self.conn, "test_ev", "E2", "tester", {"amount": 100}, at_utc="2026-06-05T00:00:00Z"
        )
        row = self.audit_trail.list_audit_logs(self.conn)[-1]
        self.conn.execute(
            "UPDATE audit_logs SET payload_json = ? WHERE seq = ?",
            ('{"amount":99999}', row["seq"]),
        )
        self.conn.commit()
        res = self.audit_trail.verify_audit_chain(self.conn)
        self.assertFalse(res["valid"])
        self.assertTrue(any(e["reason"] == "entry_hash_mismatch" for e in res["errors"]))

    def test_39_reassign_rejects_in_transit_and_same_vehicle(self):
        with self.assertRaises(ValueError):
            self.dispatch_svc.reassign_route(
                self.conn, "RT-007", "VEH-DUAL-1", "2026-06-05T00:00:00Z", "mid-flight"
            )
        with self.assertRaises(ValueError):
            self.dispatch_svc.reassign_route(
                self.conn, "RT-001", "VEH-STD-1", "2026-06-05T00:00:00Z", "self swap"
            )

    def test_40_full_three_round_coupled_evolution_workflow(self):
        # Round 1: assign hazmat & standard routes, verify cert update invalidation
        self.dispatch_svc.assign_route(self.conn, "RT-003", "VEH-HAZ-1", "2026-06-05T00:00:00Z")
        self.dispatch_svc.assign_route(self.conn, "RT-006", "VEH-STD-1", "2026-06-05T00:00:00Z")
        # Round 2: add retroactive SLA rule (must not mutate archived INV-ARC-1), recalc drafts
        arc_before = self.billing_adj.get_invoice(self.conn, "INV-ARC-1")
        self.sla_rules.add_sla_rule(
            self.conn, "SLA-E2E-RETRO", "CAR-ALPHA", 0, 3000, "2026-01-15T00:00:00Z"
        )
        self.billing_adj.recalculate_carrier_invoices(self.conn, "CAR-ALPHA", "2026-06-05T01:00:00Z")
        self.assertEqual(self.billing_adj.get_invoice(self.conn, "INV-ARC-1"), arc_before)
        self.assertEqual(self.billing_adj.get_invoice(self.conn, "INV-DRF-1")["sla_penalty_cents"], 1000)
        # Round 3: atomic batch reassign + reverse + intact audit hash chain
        batch = self.dispatch_svc.batch_reassign_routes(
            self.conn,
            [("RT-003", "VEH-DUAL-1", "hazmat move"), ("RT-006", "VEH-STD-2", "std move")],
            "2026-06-05T02:00:00Z",
        )
        self.dispatch_svc.reverse_reassignment(self.conn, batch[1]["reassign_id"], "2026-06-05T03:00:00Z")
        self.assertEqual(self.dispatch_svc.get_route(self.conn, "RT-003")["vehicle_id"], "VEH-DUAL-1")
        self.assertEqual(self.dispatch_svc.get_route(self.conn, "RT-006")["vehicle_id"], "VEH-STD-1")
        # Verify capacity conservation
        self.assertEqual(self.carrier_cfg.get_vehicle(self.conn, "VEH-HAZ-1")["reserved_kg"], 150)
        self.assertEqual(self.carrier_cfg.get_vehicle(self.conn, "VEH-DUAL-1")["reserved_kg"], 350)
        self.assertEqual(self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-1")["reserved_kg"], 450)
        self.assertEqual(self.carrier_cfg.get_vehicle(self.conn, "VEH-STD-2")["reserved_kg"], 200)
        # Verify audit chain integrity
        audit = self.audit_trail.verify_audit_chain(self.conn)
        self.assertTrue(audit["valid"])
        self.assertEqual(audit["errors"], [])


if __name__ == "__main__":
    unittest.main()
