"""Reference carrier and vehicle configuration with thread-safe cert cache invalidation."""
import threading

from .audit_trail import append_audit_event
from .db import normalize_utc, transaction

_CACHE_LOCK = threading.Lock()
_CERT_CACHE = {}
_CACHE_DB_TAG = {}


def _db_tag(conn):
    row = conn.execute("PRAGMA database_list").fetchone()
    if row and row[2]:
        return row[2]
    return f"mem:{id(conn)}"


def clear_cert_cache():
    with _CACHE_LOCK:
        _CERT_CACHE.clear()
        _CACHE_DB_TAG.clear()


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


def _cert_dict(row):
    return {
        "vehicle_id": row["vehicle_id"],
        "carrier_id": row["carrier_id"],
        "hazmat_certified": bool(row["hazmat_certified"]),
        "cold_chain_certified": bool(row["cold_chain_certified"]),
        "cert_expires_at": row["cert_expires_at"],
        "cert_version": int(row["cert_version"]),
        "active": bool(row["active"]),
    }


def get_vehicle_certs(conn, vehicle_id):
    tag = _db_tag(conn)
    with _CACHE_LOCK:
        if vehicle_id in _CERT_CACHE and _CACHE_DB_TAG.get(vehicle_id) == tag:
            return dict(_CERT_CACHE[vehicle_id])
    row = get_vehicle(conn, vehicle_id)
    if row is None:
        raise ValueError(f"vehicle not found: {vehicle_id}")
    info = _cert_dict(row)
    with _CACHE_LOCK:
        _CERT_CACHE[vehicle_id] = dict(info)
        _CACHE_DB_TAG[vehicle_id] = tag
    return info


def update_vehicle_certs(
    conn,
    vehicle_id,
    hazmat_certified,
    cold_chain_certified,
    cert_expires_at,
    actor="system",
):
    expires_norm = normalize_utc(cert_expires_at)
    with transaction(conn):
        row = get_vehicle(conn, vehicle_id)
        if row is None:
            raise ValueError(f"vehicle not found: {vehicle_id}")
        new_version = int(row["cert_version"]) + 1
        conn.execute(
            """UPDATE vehicles
               SET hazmat_certified = ?, cold_chain_certified = ?,
                   cert_expires_at = ?, cert_version = ?
               WHERE vehicle_id = ?""",
            (
                1 if hazmat_certified else 0,
                1 if cold_chain_certified else 0,
                expires_norm,
                new_version,
                vehicle_id,
            ),
        )
        updated = get_vehicle(conn, vehicle_id)
        info = _cert_dict(updated)
        append_audit_event(
            conn,
            "vehicle_certs_updated",
            vehicle_id,
            actor,
            {
                "hazmat_certified": info["hazmat_certified"],
                "cold_chain_certified": info["cold_chain_certified"],
                "cert_expires_at": info["cert_expires_at"],
                "cert_version": info["cert_version"],
            },
            at_utc=expires_norm,
        )
    with _CACHE_LOCK:
        _CERT_CACHE.pop(vehicle_id, None)
        _CACHE_DB_TAG.pop(vehicle_id, None)
    return info
