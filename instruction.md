# FleetMaintain — Multi-Round Logistics Dispatch Maintenance

You are maintaining **FleetMaintain**, an existing Python 3.11+ / SQLite WAL logistics dispatch backend in `app/`. The legacy v1 codebase serves basic read queries (`carriers`, `vehicles`, `routes`, `invoices`, `audit_logs`), but lacks safety gates, concurrency safety, UTC-effective SLA billing rules, archived-invoice immutability, reversible route reassignments, atomic batch operations, and hash-chained audit tamper detection.

Do **not** modify `app/seed_data.py`. Use Python standard library only. Preserve all legacy v1 dict keys returned by `get_carrier`, `list_vehicles`, `get_vehicle`, `get_route`, `list_routes`, `get_invoice`, `list_invoices`, and `list_audit_logs`.

## Database Schema (defined in `app/db.py: init_schema(conn)`)

- `carriers(carrier_id PK, name, active, region)`
- `vehicles(vehicle_id PK, carrier_id FK, max_capacity_kg, reserved_kg, hazmat_certified, cold_chain_certified, cert_expires_at, cert_version, active)`
- `routes(route_id PK, origin, destination, vehicle_id FK nullable, carrier_id FK nullable, cargo_weight_kg, freight_fee_cents, requires_hazmat, requires_cold_chain, status, scheduled_at, delivered_at, delay_minutes, version)`
- `route_reassignments(reassign_id PK, route_id FK, old_vehicle_id FK, new_vehicle_id FK, old_carrier_id, new_carrier_id, reason, reassigned_at, reversed, reversed_at)`
- `sla_rules(rule_id PK, carrier_id FK, grace_minutes, penalty_bps, effective_from_utc, created_at_utc)`
- `invoices(invoice_id PK, route_id FK, carrier_id FK, base_fee_cents, sla_penalty_cents, net_fee_cents, delay_minutes, delivered_at_utc, applied_rule_id FK nullable, status, archived_at_utc, billed_at_utc)`
- `audit_logs(seq PK AUTOINCREMENT, event_type, entity_id, actor, payload_json, prev_hash, entry_hash, created_at_utc)`

Legacy v1 route dict keys (MUST be preserved on `get_route`, `list_routes`, `create_route`, `assign_route`, `transition_leg_status`, `reassign_route`, `reverse_reassignment`):
`route_id`, `vehicle_id`, `carrier_id`, `cargo_weight_kg`, `freight_fee_cents`, `status`, `origin`, `destination`, `requires_hazmat`, `requires_cold_chain` (additional keys like `scheduled_at`, `delivered_at`, `delay_minutes`, `version` are permitted).

---

## Round 1 — Shared Utilities, Safety Gates, Cache Invalidation & Concurrency

### 1.1 `app/db.py`
- `get_connection(db_path) -> sqlite3.Connection`: WAL journal mode, `busy_timeout = 5000`, `PRAGMA foreign_keys = ON`, `row_factory = sqlite3.Row`. Pass `check_same_thread=False` only when needed by caller, or callers open per-thread connections.
- `transaction(conn)`: context manager supporting **savepoint-reentrant `BEGIN IMMEDIATE`**. Top-level entry issues `BEGIN IMMEDIATE` (commits on clean exit, rolls back on exception); nested entry issues `SAVEPOINT sp_<n>` (releases on clean exit, rolls back to savepoint and releases on exception). Track nesting depth per connection id (or `conn.in_transaction` + per-connection depth map).
- `normalize_utc(ts_str: str) -> str`: parse ISO-8601 timestamp string (`Z` or explicit numeric offset such as `+08:00`, `-05:00`, `+05:30`). Convert to UTC and return canonical `YYYY-MM-DDTHH:MM:SSZ`. **Raise `ValueError`** on empty/non-string input, naive timestamps (no timezone info), or invalid strings.
- `is_strict_int(v) -> bool`: return `isinstance(v, int) and not isinstance(v, bool)`.
- `half_up_div(num: int, den: int) -> int`: exact non-negative integer half-up rounding `(num * 2 + den) // (2 * den)`. Raise `ValueError` if inputs are not strict ints, `num < 0`, or `den <= 0`.

### 1.2 `app/carrier_cfg.py`
- Process-local `_CERT_CACHE: dict[str, dict]` caching vehicle certification info keyed by `vehicle_id`.
- `get_carrier(conn, carrier_id) -> dict | None`
- `list_vehicles(conn, carrier_id=None) -> list[dict]`
- `get_vehicle(conn, vehicle_id) -> dict | None`
- `clear_cert_cache() -> None`: clears `_CERT_CACHE` (thread-safe).
- `get_vehicle_certs(conn, vehicle_id) -> dict`: returns `{"vehicle_id", "carrier_id", "hazmat_certified": bool, "cold_chain_certified": bool, "cert_expires_at": str, "cert_version": int, "active": bool}`. Raises `ValueError` if vehicle not found. Populates/reads `_CERT_CACHE`.
  - IMPORTANT: Do NOT trust a cached entry across different SQLite database files if a new DB shares the same `vehicle_id`; callers may also call `clear_cert_cache()` between isolated DB tests, OR key/validate cache safely (keeping `_CERT_CACHE[vehicle_id]` populated for direct inspection while clearing/popping on `update_vehicle_certs` and optionally storing `(db_path, vehicle_id)` — prefer keeping `_CERT_CACHE` keyed by `vehicle_id` and invalidating in `update_vehicle_certs` and `clear_cert_cache()`, plus using `db_id` guard if the DB path changes!).
- `update_vehicle_certs(conn, vehicle_id, hazmat_certified, cold_chain_certified, cert_expires_at, actor="system") -> dict`:
  - Validates `cert_expires_at` with `normalize_utc`.
  - Inside `transaction(conn)`: verifies vehicle exists, updates `hazmat_certified`, `cold_chain_certified`, `cert_expires_at`, increments `cert_version`, appends an audit log (`event_type="vehicle_certs_updated"`, `entity_id=vehicle_id`), and **evicts `vehicle_id` from `_CERT_CACHE`** immediately so subsequent reads never see stale certifications.
  - Returns the fresh cert dict.

### 1.3 `app/dispatch_svc.py` (Round 1 APIs)
- `ALLOWED_LEG_TRANSITIONS`:
  - `"pending": {"assigned", "cancelled"}`
  - `"assigned": {"in_transit", "cancelled"}`
  - `"in_transit": {"delivered", "delayed"}`
  - `"delayed": {"in_transit", "delivered"}`
  - `"delivered": set()`
  - `"cancelled": set()`
- `get_route(conn, route_id) -> dict | None`
- `list_routes(conn, status=None) -> list[dict]`
- `create_route(conn, route_id, origin, destination, cargo_weight_kg, freight_fee_cents, requires_hazmat=False, requires_cold_chain=False, scheduled_at=None, actor="system") -> dict`:
  - Enforce `is_strict_int(cargo_weight_kg) and cargo_weight_kg > 0` (`ValueError` otherwise).
  - Enforce `is_strict_int(freight_fee_cents) and freight_fee_cents > 0` (`ValueError` otherwise).
  - If `scheduled_at` is provided, normalize with `normalize_utc(scheduled_at)`.
  - Insert with `status="pending"`, `version=1`, append audit event `"route_created"`, return route dict (preserving all v1 keys).
- `assign_route(conn, route_id, vehicle_id, as_of_utc, actor="system") -> dict`:
  - Normalize `as_of_utc` via `normalize_utc`.
  - Inside `transaction(conn)` (`BEGIN IMMEDIATE` so concurrent threads cannot over-book capacity):
    - Fetch route (`ValueError` if missing, `status != "pending"`, `cargo_weight_kg <= 0`, or `freight_fee_cents <= 0`).
    - Fetch fresh vehicle row & cert info via `carrier_cfg.get_vehicle_certs(conn, vehicle_id)`.
    - Reject (`ValueError`) if vehicle is missing or `not active`.
    - Reject (`ValueError`) if `requires_hazmat` and not `hazmat_certified`.
    - Reject (`ValueError`) if `requires_cold_chain` and not `cold_chain_certified`.
    - Reject (`ValueError`) if `normalize_utc(cert_expires_at) <= as_of_norm` (expired at or before assignment time).
    - Reject (`ValueError`) if `reserved_kg + cargo_weight_kg > max_capacity_kg`.
    - Increment vehicle `reserved_kg`, update route `vehicle_id`, `carrier_id`, `status="assigned"`, `version = version + 1`.
    - Append audit event `"route_assigned"`.
    - Return updated route dict with all v1 keys preserved.
- `transition_leg_status(conn, route_id, new_status, at_utc=None, actor="system") -> dict`:
  - If `at_utc` is provided, normalize with `normalize_utc(at_utc)`.
  - Inside `transaction(conn)`:
    - Fetch route (`ValueError` if missing).
    - Reject (`ValueError`) if `new_status not in ALLOWED_LEG_TRANSITIONS.get(current_status, set())`.
    - If `new_status in {"cancelled", "delivered"}` and `vehicle_id` is set: release capacity using `MAX(0, reserved_kg - cargo_weight_kg)`.
    - If `new_status == "delivered"`: set `delivered_at` to normalized `at_utc` (if provided).
    - Update `status`, `version = version + 1`.
    - Append audit event `"leg_status_changed"`.
    - Return updated route dict.

---

## Round 2 — UTC-Effective SLA Penalty Rules & Immutable Archived Invoices

### 2.1 `app/sla_rules.py`
- `add_sla_rule(conn, rule_id, carrier_id, grace_minutes, penalty_bps, effective_from_utc, actor="system") -> dict`:
  - Normalize `effective_from_utc` via `normalize_utc` (rejects naive timestamps).
  - Enforce `is_strict_int(grace_minutes) and grace_minutes >= 0`.
  - Enforce `is_strict_int(penalty_bps) and 0 <= penalty_bps <= 10000`.
  - Verify carrier exists (`ValueError` if missing).
  - Inside `transaction(conn)`: insert rule with canonical UTC `effective_from_utc` and `created_at_utc = effective_from_utc` (or explicit canonical UTC timestamp), append audit event `"sla_rule_added"`, return rule dict.
- `list_sla_rules(conn, carrier_id=None) -> list[dict]`
- `get_applicable_sla_rule(conn, carrier_id, event_utc) -> dict | None`:
  - Normalize `event_utc` via `normalize_utc`.
  - Return the carrier's rule with the latest canonical UTC `effective_from_utc <= event_norm` (tie-break by `rule_id DESC`). Compare UTC instants properly across `+08:00`, `-05:00`, and `Z`. Return `None` if no rule applies.

### 2.2 `app/billing_adj.py`
- `get_invoice(conn, invoice_id) -> dict | None`
- `list_invoices(conn, carrier_id=None, status=None) -> list[dict]`
- `archive_invoice(conn, invoice_id, archived_at_utc, actor="system") -> dict`:
  - Normalize `archived_at_utc` via `normalize_utc`.
  - Inside `transaction(conn)`: reject (`ValueError`) if invoice missing or already `status == "archived"`. Set `status="archived"`, `archived_at_utc=archived_norm`. Append audit event `"invoice_archived"`. Return invoice dict.
- `update_invoice(conn, invoice_id, **fields) -> dict`:
  - Inside `transaction(conn)`: fetch invoice (`ValueError` if missing).
  - **Immutability invariant**: if `status == "archived"`, **raise `ValueError("archived invoice is immutable")`**.
  - Allowed updatable fields: `base_fee_cents` (strict int `> 0`), `delay_minutes` (strict int `>= 0`), `delivered_at_utc` (normalized UTC). Reject unknown fields with `ValueError`. Recompute nothing unless caller invokes `recalculate_carrier_invoices`. Append audit event `"invoice_updated"`. Return invoice dict.
- `recalculate_carrier_invoices(conn, carrier_id, as_of_utc, actor="system") -> dict`:
  - Normalize `as_of_utc` via `normalize_utc`.
  - Inside `transaction(conn)`:
    - Verify carrier exists (`ValueError` if missing).
    - Inspect all invoices for `carrier_id` ordered by `invoice_id ASC`:
      - If `status == "archived"`: **leave completely untouched** (even if a newly added retroactive SLA rule has an earlier `effective_from_utc`) and append `invoice_id` to `skipped_archived_ids`.
      - If `status == "draft"`: look up `rule = get_applicable_sla_rule(conn, carrier_id, invoice["delivered_at_utc"])`. If `rule` exists and `invoice["delay_minutes"] > rule["grace_minutes"]`, compute `penalty = half_up_div(base_fee_cents * rule["penalty_bps"], 10000)` and `applied_rule_id = rule["rule_id"]`; otherwise `penalty = 0` and `applied_rule_id = rule["rule_id"] if rule else None`. Compute `net_fee_cents = max(0, base_fee_cents - penalty)`. Update invoice row (`sla_penalty_cents`, `net_fee_cents`, `applied_rule_id`, `billed_at_utc = as_of_norm`). Append `invoice_id` to `updated_ids`.
    - Append audit event `"carrier_invoices_recalculated"` with summary payload.
    - Return `{"carrier_id": carrier_id, "updated_ids": updated_ids, "skipped_archived_ids": skipped_archived_ids, "as_of_utc": as_of_norm}`.

---

## Round 3 — Reversible Route Reassignments, Atomic Batch Ops & Hash-Chained Audit Trail

### 3.1 `app/dispatch_svc.py` (Round 3 APIs)
- `reassign_route(conn, route_id, new_vehicle_id, as_of_utc, reason, actor="system") -> dict`:
  - Normalize `as_of_utc` via `normalize_utc`. Require non-empty `reason`.
  - Inside `transaction(conn)`:
    - Fetch route (`ValueError` if missing). Require `status in {"assigned", "delayed"}`.
    - Require `new_vehicle_id != old_vehicle_id` (`ValueError` if same).
    - Enforce R1 cert/expiry/active/capacity gates on `new_vehicle_id` (using `carrier_cfg.get_vehicle_certs` + fresh DB `reserved_kg`/`max_capacity_kg` check).
    - Release capacity from `old_vehicle_id` (`MAX(0, reserved_kg - cargo_weight_kg)`) and reserve on `new_vehicle_id` (`reserved_kg + cargo_weight_kg`).
    - Update route `vehicle_id = new_vehicle_id`, `carrier_id = new_carrier_id`, `version = version + 1`.
    - Generate `reassign_id` (e.g. `f"RSG-{route_id}-V{new_version}"`), insert row into `route_reassignments` with `reversed = 0`.
    - Append audit event `"route_reassigned"`.
    - Return `{"reassign_id": reassign_id, "route": route_dict, "old_vehicle_id": old_vehicle_id, "new_vehicle_id": new_vehicle_id, "reassigned_at": as_of_norm}`.
- `reverse_reassignment(conn, reassign_id, as_of_utc, actor="system") -> dict`:
  - Normalize `as_of_utc` via `normalize_utc`.
  - Inside `transaction(conn)`:
    - Fetch reassignment row (`ValueError` if missing or `reversed == 1`).
    - Fetch route (`ValueError` if missing or `route["vehicle_id"] != row["new_vehicle_id"]` or `status not in {"assigned", "delayed"}`).
    - Enforce R1 cert/expiry/active/capacity gates on `old_vehicle_id` at `as_of_norm` (if the original vehicle's cert was revoked/expired or it lacks capacity, reject the reversal atomically).
    - Release capacity from `new_vehicle_id` (`MAX(0, reserved_kg - cargo_weight_kg)`) and reserve on `old_vehicle_id`.
    - Restore route `vehicle_id = old_vehicle_id`, `carrier_id = old_carrier_id`, `version = version + 1`.
    - Update `route_reassignments SET reversed = 1, reversed_at = as_of_norm`.
    - Append audit event `"reassignment_reversed"`.
    - Return `{"reassign_id": reassign_id, "route": route_dict, "restored_vehicle_id": old_vehicle_id, "reversed_at": as_of_norm}`.
- `batch_reassign_routes(conn, operations, as_of_utc, actor="system") -> list[dict]`:
  - `operations`: sequence of dicts or 3-tuples `(route_id, new_vehicle_id, reason)` (support both `{"route_id", "new_vehicle_id", "reason"}` and `(route_id, new_vehicle_id, reason)`).
  - Execute ALL items inside a **single outer `transaction(conn)`** (`BEGIN IMMEDIATE`). Each item invokes `reassign_route(...)` (using savepoints internally). If **any** item fails, the entire batch rolls back atomically — zero partial capacity transfers, zero route updates, zero `route_reassignments` rows, zero stray `audit_logs` rows.
  - Return the list of `reassign_route` result dicts.

### 3.2 `app/audit_trail.py`
- Canonical hash formula:
  - `payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))`
  - `raw = f"{prev_hash}|{event_type}|{entity_id}|{actor}|{payload_json}|{created_at_utc}"`
  - `entry_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()`
- `GENESIS_HASH = "GENESIS"`
- `list_audit_logs(conn, entity_id=None) -> list[dict]`
- `append_audit_event(conn, event_type, entity_id, actor, payload, at_utc=None) -> dict`:
  - If `at_utc` is provided, normalize via `normalize_utc(at_utc)`; otherwise use `"2026-01-01T00:00:00Z"` or current UTC `datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")`.
  - Read latest `entry_hash` ordered by `seq DESC LIMIT 1` (or `GENESIS_HASH` if empty).
  - Compute `entry_hash`, insert row into `audit_logs`, return inserted row dict.
- `verify_audit_chain(conn) -> dict`:
  - Read all rows ordered by `seq ASC`.
  - Starting with `expected_prev = "GENESIS"`, for every row verify:
    1. `row["prev_hash"] == expected_prev` (catches forged `prev_hash` even when `entry_hash` is recomputed!).
    2. `row["entry_hash"] == sha256(f"{row['prev_hash']}|{row['event_type']}|{row['entity_id']}|{row['actor']}|{row['payload_json']}|{row['created_at_utc']}")` (catches tampered payload/fields/`entry_hash`).
    3. Advance `expected_prev = row["entry_hash"]`.
  - Return `{"valid": len(errors) == 0, "checked": len(rows), "errors": errors}` where each error is a descriptive dict or string containing `seq` and reason (`"prev_hash_mismatch"` / `"entry_hash_mismatch"`).
