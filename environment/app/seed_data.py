"""Deterministic synthetic fixtures for FleetMaintain (zero real carrier/customer data)."""
import hashlib
import json

GENESIS_HASH = "GENESIS"


def _compute_hash(prev_hash, event_type, entity_id, actor, payload_json, created_at_utc):
    raw = f"{prev_hash}|{event_type}|{entity_id}|{actor}|{payload_json}|{created_at_utc}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def seed_database(conn):
    """Populate synthetic carriers, vehicles, routes, SLA rules, invoices, and genesis audits."""
    carriers = [
        ("CAR-ALPHA", "Alpha Freight Lines", 1, "north"),
        ("CAR-BETA", "Beta Regional Express", 1, "south"),
        ("CAR-COLD", "PolarCold Transport", 1, "east"),
        ("CAR-HAZ", "ShieldHaz Carriers", 1, "west"),
    ]
    conn.executemany(
        "INSERT INTO carriers (carrier_id, name, active, region) VALUES (?, ?, ?, ?)",
        carriers,
    )

    vehicles = [
        ("VEH-STD-1", "CAR-ALPHA", 1000, 300, 0, 0, "2027-12-31T23:59:59Z", 1, 1),
        ("VEH-STD-2", "CAR-BETA", 1200, 200, 0, 0, "2027-12-31T23:59:59Z", 1, 1),
        ("VEH-HAZ-1", "CAR-HAZ", 800, 150, 1, 0, "2027-06-30T23:59:59Z", 1, 1),
        ("VEH-COLD-1", "CAR-COLD", 900, 200, 0, 1, "2027-09-30T23:59:59Z", 1, 1),
        ("VEH-DUAL-1", "CAR-HAZ", 1500, 100, 1, 1, "2027-12-31T23:59:59Z", 1, 1),
        ("VEH-EXP-1", "CAR-HAZ", 600, 0, 1, 1, "2025-12-31T23:59:59Z", 1, 1),
    ]
    conn.executemany(
        """INSERT INTO vehicles (
            vehicle_id, carrier_id, max_capacity_kg, reserved_kg,
            hazmat_certified, cold_chain_certified, cert_expires_at, cert_version, active
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        vehicles,
    )

    routes = [
        ("RT-001", "HUB-A", "HUB-B", "VEH-STD-1", "CAR-ALPHA", 300, 15000, 0, 0, "assigned", "2026-06-01T08:00:00Z", None, 0, 1),
        ("RT-002", "HUB-B", "HUB-C", "VEH-STD-2", "CAR-BETA", 200, 12000, 0, 0, "assigned", "2026-06-01T09:00:00Z", None, 0, 1),
        ("RT-003", "HUB-A", "HUB-D", None, None, 250, 18000, 1, 0, "pending", "2026-06-02T08:00:00Z", None, 0, 1),
        ("RT-004", "HUB-C", "HUB-E", None, None, 200, 21000, 0, 1, "pending", "2026-06-02T09:00:00Z", None, 0, 1),
        ("RT-005", "HUB-D", "HUB-F", None, None, 300, 32000, 1, 1, "pending", "2026-06-02T10:00:00Z", None, 0, 1),
        ("RT-006", "HUB-E", "HUB-A", None, None, 150, 9500, 0, 0, "pending", "2026-06-02T11:00:00Z", None, 0, 1),
        ("RT-007", "HUB-F", "HUB-B", "VEH-HAZ-1", "CAR-HAZ", 150, 16000, 1, 0, "in_transit", "2026-05-20T08:00:00Z", None, 0, 1),
        ("RT-008", "HUB-B", "HUB-D", "VEH-COLD-1", "CAR-COLD", 200, 24000, 0, 1, "delayed", "2026-05-25T08:00:00Z", None, 45, 1),
        ("RT-009", "HUB-A", "HUB-C", "VEH-STD-1", "CAR-ALPHA", 180, 10000, 0, 0, "delivered", "2026-03-01T08:00:00Z", "2026-03-01T14:00:00Z", 60, 1),
        ("RT-010", "HUB-C", "HUB-A", "VEH-STD-1", "CAR-ALPHA", 220, 10001, 0, 0, "delivered", "2026-05-10T08:00:00Z", "2026-05-10T15:00:00Z", 90, 1),
        ("RT-011", "HUB-D", "HUB-B", "VEH-STD-2", "CAR-BETA", 190, 20000, 0, 0, "delivered", "2026-03-15T08:00:00Z", "2026-03-15T16:00:00Z", 120, 1),
        ("RT-012", "HUB-F", "HUB-E", "VEH-DUAL-1", "CAR-HAZ", 100, 15555, 1, 1, "assigned", "2026-06-03T08:00:00Z", None, 0, 1),
    ]
    conn.executemany(
        """INSERT INTO routes (
            route_id, origin, destination, vehicle_id, carrier_id, cargo_weight_kg,
            freight_fee_cents, requires_hazmat, requires_cold_chain, status,
            scheduled_at, delivered_at, delay_minutes, version
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        routes,
    )

    sla_rules = [
        ("SLA-001", "CAR-ALPHA", 30, 500, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        ("SLA-002", "CAR-ALPHA", 20, 1000, "2026-05-01T00:00:00Z", "2026-05-01T00:00:00Z"),
        ("SLA-003", "CAR-BETA", 45, 750, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        ("SLA-004", "CAR-COLD", 15, 1200, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
    ]
    conn.executemany(
        """INSERT INTO sla_rules (
            rule_id, carrier_id, grace_minutes, penalty_bps, effective_from_utc, created_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?)""",
        sla_rules,
    )

    invoices = [
        ("INV-ARC-1", "RT-009", "CAR-ALPHA", 10000, 500, 9500, 60, "2026-03-01T14:00:00Z", "SLA-001", "archived", "2026-03-05T00:00:00Z", "2026-03-02T00:00:00Z"),
        ("INV-ARC-2", "RT-011", "CAR-BETA", 20000, 1500, 18500, 120, "2026-03-15T16:00:00Z", "SLA-003", "archived", "2026-03-20T00:00:00Z", "2026-03-16T00:00:00Z"),
        ("INV-DRF-1", "RT-010", "CAR-ALPHA", 10001, 0, 10001, 90, "2026-05-10T15:00:00Z", None, "draft", None, None),
        ("INV-DRF-2", "RT-008", "CAR-COLD", 24000, 0, 24000, 45, "2026-05-25T12:00:00Z", None, "draft", None, None),
    ]
    conn.executemany(
        """INSERT INTO invoices (
            invoice_id, route_id, carrier_id, base_fee_cents, sla_penalty_cents,
            net_fee_cents, delay_minutes, delivered_at_utc, applied_rule_id,
            status, archived_at_utc, billed_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        invoices,
    )

    p1 = json.dumps({"carriers": 4, "vehicles": 6}, sort_keys=True, separators=(",", ":"))
    h1 = _compute_hash(GENESIS_HASH, "seed_initialized", "FLEET", "system", p1, "2026-01-01T00:00:00Z")
    p2 = json.dumps({"routes": 12, "invoices": 4}, sort_keys=True, separators=(",", ":"))
    h2 = _compute_hash(h1, "seed_fixtures_loaded", "FLEET", "system", p2, "2026-01-01T00:01:00Z")

    conn.execute(
        """INSERT INTO audit_logs (
            event_type, entity_id, actor, payload_json, prev_hash, entry_hash, created_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        ("seed_initialized", "FLEET", "system", p1, GENESIS_HASH, h1, "2026-01-01T00:00:00Z"),
    )
    conn.execute(
        """INSERT INTO audit_logs (
            event_type, entity_id, actor, payload_json, prev_hash, entry_hash, created_at_utc
        ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        ("seed_fixtures_loaded", "FLEET", "system", p2, h1, h2, "2026-01-01T00:01:00Z"),
    )
    conn.commit()
