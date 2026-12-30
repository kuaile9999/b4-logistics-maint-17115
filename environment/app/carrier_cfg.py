"""Baseline v1 carrier and vehicle configuration (cache never invalidated)."""
_CERT_CACHE = {}


def clear_cert_cache():
    _CERT_CACHE.clear()


def get_carrier(conn, carrier_id):
    row = conn.execute("SELECT * FROM carriers WHERE carrier_id = ?", (carrier_id,)).fetchone()
    return dict(row) if row else None


def list_vehicles(conn, carrier_id=None):
    if carrier_id is not None:
        rows = conn.execute(
            "SELECT * FROM vehicles WHERE carrier_id = ? ORDER BY vehicle_id", (carrier_id,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM vehicles ORDER BY vehicle_id").fetchall()
    return [dict(r) for r in rows]


def get_vehicle(conn, vehicle_id):
    row = conn.execute("SELECT * FROM vehicles WHERE vehicle_id = ?", (vehicle_id,)).fetchone()
    return dict(row) if row else None


def get_vehicle_certs(conn, vehicle_id):
    if vehicle_id in _CERT_CACHE:
        return dict(_CERT_CACHE[vehicle_id])
    row = get_vehicle(conn, vehicle_id)
    if row is None:
        raise ValueError(f"vehicle not found: {vehicle_id}")
    info = {
        "vehicle_id": row["vehicle_id"],
        "carrier_id": row["carrier_id"],
        "hazmat_certified": bool(row["hazmat_certified"]),
        "cold_chain_certified": bool(row["cold_chain_certified"]),
        "cert_expires_at": row["cert_expires_at"],
        "cert_version": int(row["cert_version"]),
        "active": bool(row["active"]),
    }
    _CERT_CACHE[vehicle_id] = dict(info)
    return info


def update_vehicle_certs(conn, vehicle_id, hazmat_certified, cold_chain_certified, cert_expires_at, actor="system"):
    raise NotImplementedError("Round 1: update_vehicle_certs not implemented in baseline")
