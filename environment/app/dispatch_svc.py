"""Baseline v1 dispatch service (no safety gates, no FSM, no R3 reassignments)."""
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


def _route_dict(row):
    return dict(row) if row else None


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
    raise NotImplementedError("Round 1: create_route validation not implemented in baseline")


def assign_route(conn, route_id, vehicle_id, as_of_utc, actor="system"):
    raise NotImplementedError("Round 1: assign_route safety gates not implemented in baseline")


def transition_leg_status(conn, route_id, new_status, at_utc=None, actor="system"):
    raise NotImplementedError("Round 1: transition_leg_status FSM not implemented in baseline")


def reassign_route(conn, route_id, new_vehicle_id, as_of_utc, reason, actor="system"):
    raise NotImplementedError("Round 3: reassign_route not implemented in baseline")


def reverse_reassignment(conn, reassign_id, as_of_utc, actor="system"):
    raise NotImplementedError("Round 3: reverse_reassignment not implemented in baseline")


def batch_reassign_routes(conn, operations, as_of_utc, actor="system"):
    raise NotImplementedError("Round 3: batch_reassign_routes not implemented in baseline")
