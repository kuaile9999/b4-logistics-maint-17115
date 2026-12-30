"""Reference dispatch service (R1 gates/FSM/concurrency + R3 reversible/atomic batch reassign)."""
from .audit_trail import append_audit_event
from .carrier_cfg import get_vehicle_certs
from .db import is_strict_int, normalize_utc, transaction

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

ALLOWED_LEG_TRANSITIONS = {
    "pending": {"assigned", "cancelled"},
    "assigned": {"in_transit", "cancelled"},
    "in_transit": {"delivered", "delayed"},
    "delayed": {"in_transit", "delivered"},
    "delivered": set(),
    "cancelled": set(),
}


def _route_dict(row):
    return dict(row) if row else None


def _check_vehicle_eligibility(conn, vehicle_id, requires_hazmat, requires_cold_chain, cargo_weight_kg, as_of_norm):
    certs = get_vehicle_certs(conn, vehicle_id)
    if not certs["active"]:
        raise ValueError(f"vehicle is inactive: {vehicle_id}")
    if requires_hazmat and not certs["hazmat_certified"]:
        raise ValueError(f"vehicle lacks hazmat certification: {vehicle_id}")
    if requires_cold_chain and not certs["cold_chain_certified"]:
        raise ValueError(f"vehicle lacks cold-chain certification: {vehicle_id}")
    if normalize_utc(certs["cert_expires_at"]) <= as_of_norm:
        raise ValueError(f"vehicle certification expired: {vehicle_id}")
    veh = conn.execute(
        "SELECT max_capacity_kg, reserved_kg, carrier_id FROM vehicles WHERE vehicle_id = ?",
        (vehicle_id,),
    ).fetchone()
    if veh is None:
        raise ValueError(f"vehicle not found: {vehicle_id}")
    if int(veh["reserved_kg"]) + cargo_weight_kg > int(veh["max_capacity_kg"]):
        raise ValueError(
            f"vehicle capacity exceeded for {vehicle_id}: "
            f"{veh['reserved_kg']} + {cargo_weight_kg} > {veh['max_capacity_kg']}"
        )
    return veh


def get_route(conn, route_id):
    row = conn.execute("SELECT * FROM routes WHERE route_id = ?", (route_id,)).fetchone()
    return _route_dict(row)


def list_routes(conn, status=None):
    if status is not None:
        rows = conn.execute(
            "SELECT * FROM routes WHERE status = ? ORDER BY route_id", (status,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM routes ORDER BY route_id").fetchall()
    return [_route_dict(r) for r in rows]


def create_route(
    conn,
    route_id,
    origin,
    destination,
    cargo_weight_kg,
    freight_fee_cents,
    requires_hazmat=False,
    requires_cold_chain=False,
    scheduled_at=None,
    actor="system",
):
    if not is_strict_int(cargo_weight_kg) or cargo_weight_kg <= 0:
        raise ValueError("cargo_weight_kg must be a positive strict integer")
    if not is_strict_int(freight_fee_cents) or freight_fee_cents <= 0:
        raise ValueError("freight_fee_cents must be a positive strict integer")
    sched_norm = normalize_utc(scheduled_at) if scheduled_at is not None else None
    with transaction(conn):
        conn.execute(
            """INSERT INTO routes (
                route_id, origin, destination, vehicle_id, carrier_id,
                cargo_weight_kg, freight_fee_cents, requires_hazmat, requires_cold_chain,
                status, scheduled_at, delivered_at, delay_minutes, version
            ) VALUES (?, ?, ?, NULL, NULL, ?, ?, ?, ?, 'pending', ?, NULL, 0, 1)""",
            (
                route_id,
                origin,
                destination,
                cargo_weight_kg,
                freight_fee_cents,
                1 if requires_hazmat else 0,
                1 if requires_cold_chain else 0,
                sched_norm,
            ),
        )
        route = get_route(conn, route_id)
        append_audit_event(
            conn,
            "route_created",
            route_id,
            actor,
            {
                "origin": origin,
                "destination": destination,
                "cargo_weight_kg": cargo_weight_kg,
                "freight_fee_cents": freight_fee_cents,
                "requires_hazmat": bool(requires_hazmat),
                "requires_cold_chain": bool(requires_cold_chain),
            },
            at_utc=sched_norm,
        )
    return route


def assign_route(conn, route_id, vehicle_id, as_of_utc, actor="system"):
    as_of_norm = normalize_utc(as_of_utc)
    with transaction(conn):
        route = get_route(conn, route_id)
        if route is None:
            raise ValueError(f"route not found: {route_id}")
        if route["status"] != "pending":
            raise ValueError(f"route must be pending to assign: {route['status']}")
        if not is_strict_int(route["cargo_weight_kg"]) or route["cargo_weight_kg"] <= 0:
            raise ValueError("cargo_weight_kg must be positive")
        if not is_strict_int(route["freight_fee_cents"]) or route["freight_fee_cents"] <= 0:
            raise ValueError("freight_fee_cents must be positive")
        veh = _check_vehicle_eligibility(
            conn,
            vehicle_id,
            bool(route["requires_hazmat"]),
            bool(route["requires_cold_chain"]),
            int(route["cargo_weight_kg"]),
            as_of_norm,
        )
        conn.execute(
            "UPDATE vehicles SET reserved_kg = reserved_kg + ? WHERE vehicle_id = ?",
            (route["cargo_weight_kg"], vehicle_id),
        )
        new_version = int(route["version"]) + 1
        conn.execute(
            """UPDATE routes
               SET vehicle_id = ?, carrier_id = ?, status = 'assigned', version = ?
               WHERE route_id = ?""",
            (vehicle_id, veh["carrier_id"], new_version, route_id),
        )
        updated = get_route(conn, route_id)
        append_audit_event(
            conn,
            "route_assigned",
            route_id,
            actor,
            {
                "vehicle_id": vehicle_id,
                "carrier_id": veh["carrier_id"],
                "cargo_weight_kg": route["cargo_weight_kg"],
                "version": new_version,
            },
            at_utc=as_of_norm,
        )
    return updated


def transition_leg_status(conn, route_id, new_status, at_utc=None, actor="system"):
    at_norm = normalize_utc(at_utc) if at_utc is not None else None
    with transaction(conn):
        route = get_route(conn, route_id)
        if route is None:
            raise ValueError(f"route not found: {route_id}")
        cur_status = route["status"]
        if new_status not in ALLOWED_LEG_TRANSITIONS.get(cur_status, set()):
            raise ValueError(f"invalid leg transition: {cur_status} -> {new_status}")
        if new_status in {"cancelled", "delivered"} and route["vehicle_id"] is not None:
            conn.execute(
                "UPDATE vehicles SET reserved_kg = MAX(0, reserved_kg - ?) WHERE vehicle_id = ?",
                (route["cargo_weight_kg"], route["vehicle_id"]),
            )
        delivered_at = at_norm if new_status == "delivered" and at_norm is not None else route["delivered_at"]
        new_version = int(route["version"]) + 1
        conn.execute(
            """UPDATE routes
               SET status = ?, delivered_at = ?, version = ?
               WHERE route_id = ?""",
            (new_status, delivered_at, new_version, route_id),
        )
        updated = get_route(conn, route_id)
        append_audit_event(
            conn,
            "leg_status_changed",
            route_id,
            actor,
            {"from_status": cur_status, "to_status": new_status, "version": new_version},
            at_utc=at_norm,
        )
    return updated


def reassign_route(conn, route_id, new_vehicle_id, as_of_utc, reason, actor="system"):
    as_of_norm = normalize_utc(as_of_utc)
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reassign reason must be non-empty")
    with transaction(conn):
        route = get_route(conn, route_id)
        if route is None:
            raise ValueError(f"route not found: {route_id}")
        if route["status"] not in {"assigned", "delayed"}:
            raise ValueError(f"route status not reassignable: {route['status']}")
        old_vehicle_id = route["vehicle_id"]
        old_carrier_id = route["carrier_id"]
        if new_vehicle_id == old_vehicle_id:
            raise ValueError("new_vehicle_id must differ from current vehicle_id")
        new_veh = _check_vehicle_eligibility(
            conn,
            new_vehicle_id,
            bool(route["requires_hazmat"]),
            bool(route["requires_cold_chain"]),
            int(route["cargo_weight_kg"]),
            as_of_norm,
        )
        if old_vehicle_id is not None:
            conn.execute(
                "UPDATE vehicles SET reserved_kg = MAX(0, reserved_kg - ?) WHERE vehicle_id = ?",
                (route["cargo_weight_kg"], old_vehicle_id),
            )
        conn.execute(
            "UPDATE vehicles SET reserved_kg = reserved_kg + ? WHERE vehicle_id = ?",
            (route["cargo_weight_kg"], new_vehicle_id),
        )
        new_version = int(route["version"]) + 1
        conn.execute(
            """UPDATE routes
               SET vehicle_id = ?, carrier_id = ?, version = ?
               WHERE route_id = ?""",
            (new_vehicle_id, new_veh["carrier_id"], new_version, route_id),
        )
        reassign_id = f"RSG-{route_id}-V{new_version}"
        conn.execute(
            """INSERT INTO route_reassignments (
                reassign_id, route_id, old_vehicle_id, new_vehicle_id,
                old_carrier_id, new_carrier_id, reason, reassigned_at, reversed, reversed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, NULL)""",
            (
                reassign_id,
                route_id,
                old_vehicle_id,
                new_vehicle_id,
                old_carrier_id,
                new_veh["carrier_id"],
                reason.strip(),
                as_of_norm,
            ),
        )
        updated = get_route(conn, route_id)
        append_audit_event(
            conn,
            "route_reassigned",
            route_id,
            actor,
            {
                "reassign_id": reassign_id,
                "old_vehicle_id": old_vehicle_id,
                "new_vehicle_id": new_vehicle_id,
                "reason": reason.strip(),
                "version": new_version,
            },
            at_utc=as_of_norm,
        )
    return {
        "reassign_id": reassign_id,
        "route": updated,
        "old_vehicle_id": old_vehicle_id,
        "new_vehicle_id": new_vehicle_id,
        "reassigned_at": as_of_norm,
    }


def reverse_reassignment(conn, reassign_id, as_of_utc, actor="system"):
    as_of_norm = normalize_utc(as_of_utc)
    with transaction(conn):
        rec = conn.execute(
            "SELECT * FROM route_reassignments WHERE reassign_id = ?", (reassign_id,)
        ).fetchone()
        if rec is None:
            raise ValueError(f"reassignment not found: {reassign_id}")
        if int(rec["reversed"]) == 1:
            raise ValueError(f"reassignment already reversed: {reassign_id}")
        route = get_route(conn, rec["route_id"])
        if route is None:
            raise ValueError(f"route not found: {rec['route_id']}")
        if route["vehicle_id"] != rec["new_vehicle_id"]:
            raise ValueError(f"route vehicle diverged from reassignment target: {route['route_id']}")
        if route["status"] not in {"assigned", "delayed"}:
            raise ValueError(f"route status cannot be reversed: {route['status']}")
        old_veh = _check_vehicle_eligibility(
            conn,
            rec["old_vehicle_id"],
            bool(route["requires_hazmat"]),
            bool(route["requires_cold_chain"]),
            int(route["cargo_weight_kg"]),
            as_of_norm,
        )
        conn.execute(
            "UPDATE vehicles SET reserved_kg = MAX(0, reserved_kg - ?) WHERE vehicle_id = ?",
            (route["cargo_weight_kg"], rec["new_vehicle_id"]),
        )
        conn.execute(
            "UPDATE vehicles SET reserved_kg = reserved_kg + ? WHERE vehicle_id = ?",
            (route["cargo_weight_kg"], rec["old_vehicle_id"]),
        )
        new_version = int(route["version"]) + 1
        conn.execute(
            """UPDATE routes
               SET vehicle_id = ?, carrier_id = ?, version = ?
               WHERE route_id = ?""",
            (rec["old_vehicle_id"], old_veh["carrier_id"], new_version, route["route_id"]),
        )
        conn.execute(
            "UPDATE route_reassignments SET reversed = 1, reversed_at = ? WHERE reassign_id = ?",
            (as_of_norm, reassign_id),
        )
        updated = get_route(conn, route["route_id"])
        append_audit_event(
            conn,
            "reassignment_reversed",
            route["route_id"],
            actor,
            {
                "reassign_id": reassign_id,
                "restored_vehicle_id": rec["old_vehicle_id"],
                "from_vehicle_id": rec["new_vehicle_id"],
                "version": new_version,
            },
            at_utc=as_of_norm,
        )
    return {
        "reassign_id": reassign_id,
        "route": updated,
        "restored_vehicle_id": rec["old_vehicle_id"],
        "reversed_at": as_of_norm,
    }


def batch_reassign_routes(conn, operations, as_of_utc, actor="system"):
    as_of_norm = normalize_utc(as_of_utc)
    results = []
    with transaction(conn):
        for op in operations:
            if isinstance(op, dict):
                route_id = op["route_id"]
                new_vehicle_id = op["new_vehicle_id"]
                reason = op["reason"]
            else:
                route_id, new_vehicle_id, reason = op
            results.append(
                reassign_route(conn, route_id, new_vehicle_id, as_of_norm, reason, actor=actor)
            )
    return results
