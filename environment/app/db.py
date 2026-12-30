"""Baseline v1 database helpers for FleetMaintain (missing UTC & half-up helpers)."""
from contextlib import contextmanager
import sqlite3

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS carriers (
    carrier_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    region TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vehicles (
    vehicle_id TEXT PRIMARY KEY,
    carrier_id TEXT NOT NULL,
    max_capacity_kg INTEGER NOT NULL,
    reserved_kg INTEGER NOT NULL DEFAULT 0,
    hazmat_certified INTEGER NOT NULL DEFAULT 0,
    cold_chain_certified INTEGER NOT NULL DEFAULT 0,
    cert_expires_at TEXT NOT NULL,
    cert_version INTEGER NOT NULL DEFAULT 1,
    active INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (carrier_id) REFERENCES carriers(carrier_id)
);

CREATE TABLE IF NOT EXISTS routes (
    route_id TEXT PRIMARY KEY,
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    vehicle_id TEXT,
    carrier_id TEXT,
    cargo_weight_kg INTEGER NOT NULL,
    freight_fee_cents INTEGER NOT NULL,
    requires_hazmat INTEGER NOT NULL DEFAULT 0,
    requires_cold_chain INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    scheduled_at TEXT,
    delivered_at TEXT,
    delay_minutes INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(vehicle_id),
    FOREIGN KEY (carrier_id) REFERENCES carriers(carrier_id)
);

CREATE TABLE IF NOT EXISTS route_reassignments (
    reassign_id TEXT PRIMARY KEY,
    route_id TEXT NOT NULL,
    old_vehicle_id TEXT NOT NULL,
    new_vehicle_id TEXT NOT NULL,
    old_carrier_id TEXT,
    new_carrier_id TEXT,
    reason TEXT NOT NULL,
    reassigned_at TEXT NOT NULL,
    reversed INTEGER NOT NULL DEFAULT 0,
    reversed_at TEXT,
    FOREIGN KEY (route_id) REFERENCES routes(route_id),
    FOREIGN KEY (old_vehicle_id) REFERENCES vehicles(vehicle_id),
    FOREIGN KEY (new_vehicle_id) REFERENCES vehicles(vehicle_id)
);

CREATE TABLE IF NOT EXISTS sla_rules (
    rule_id TEXT PRIMARY KEY,
    carrier_id TEXT NOT NULL,
    grace_minutes INTEGER NOT NULL,
    penalty_bps INTEGER NOT NULL,
    effective_from_utc TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    FOREIGN KEY (carrier_id) REFERENCES carriers(carrier_id)
);

CREATE TABLE IF NOT EXISTS invoices (
    invoice_id TEXT PRIMARY KEY,
    route_id TEXT NOT NULL,
    carrier_id TEXT NOT NULL,
    base_fee_cents INTEGER NOT NULL,
    sla_penalty_cents INTEGER NOT NULL DEFAULT 0,
    net_fee_cents INTEGER NOT NULL,
    delay_minutes INTEGER NOT NULL DEFAULT 0,
    delivered_at_utc TEXT NOT NULL,
    applied_rule_id TEXT,
    status TEXT NOT NULL,
    archived_at_utc TEXT,
    billed_at_utc TEXT,
    FOREIGN KEY (route_id) REFERENCES routes(route_id),
    FOREIGN KEY (carrier_id) REFERENCES carriers(carrier_id),
    FOREIGN KEY (applied_rule_id) REFERENCES sla_rules(rule_id)
);

CREATE TABLE IF NOT EXISTS audit_logs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);
"""


def get_connection(db_path):
    conn = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn):
    conn.executescript(SCHEMA_SQL)


@contextmanager
def transaction(conn):
    """Baseline non-reentrant transaction helper."""
    conn.execute("BEGIN")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def normalize_utc(ts_str):
    """Baseline v1 leaves strings unnormalized (buggy: accepts naive & skewed offsets)."""
    return str(ts_str).strip()
