# FleetMaintain — Subtask Dependency Graph

```mermaid
flowchart TD
    M1["M1: Foundation (db.py WAL + savepoint tx + normalize_utc + half_up_div + v1 parity)"]
    M2["M2: Round 1 (carrier_cfg.py cert cache invalidation + dispatch_svc.py gates/FSM/12-thread lock)"]
    M3["M3: Round 2 (sla_rules.py UTC cutoffs + billing_adj.py immutable archives & penny math)"]
    M4["M4: Round 3 (dispatch_svc.py reversible/atomic batch + audit_trail.py SHA-256 chain)"]
    M5["M5: Coupled End-to-End Verification (R1+R2+R3 + capacity conservation + audit verify)"]

    M1 --> M2
    M1 --> M3
    M2 --> M4
    M3 --> M5
    M4 --> M5
```

- **M1** provides savepoint-reentrant `BEGIN IMMEDIATE` transactions, canonical UTC normalization, and integer half-up math required by all downstream rounds.
- **M2** couples `carrier_cfg._CERT_CACHE` invalidation with `dispatch_svc.assign_route` safety gates and concurrent capacity locks.
- **M3** enforces UTC cutoff selection across timezone offsets and guarantees retroactive SLA rules never mutate `archived` invoices.
- **M4** builds reversible route reassignments and atomic `batch_reassign_routes` directly atop M2 eligibility gates and `audit_trail` SHA-256 hash chaining.
- **M5** verifies all 3 rounds together under a single conservation and tamper-resistance check.
