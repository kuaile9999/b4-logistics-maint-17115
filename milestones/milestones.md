# FleetMaintain — Milestone Breakdown (`b4_logistics_maint_17115`)

| Milestone | Scope | Modules | Checkpoint |
| :--- | :--- | :--- | :--- |
| **M1** | Foundation: schema, v1 parity, UTC offset normalization, strict-int & half-up helpers | `db.py`, `seed_data.py` | `milestones/checkpoints/check_m1.py` |
| **M2** | Round 1: hazmat/cold-chain cert gates, cache invalidation, leg FSM, 12-thread capacity locks | `carrier_cfg.py`, `dispatch_svc.py` | `milestones/checkpoints/check_m2.py` |
| **M3** | Round 2: UTC-effective SLA rules, immutable archived invoices, half-up penny recalculation | `sla_rules.py`, `billing_adj.py` | `milestones/checkpoints/check_m3.py` |
| **M4** | Round 3: reversible reassignments, atomic batch rollback, SHA-256 audit chain tamper checks | `dispatch_svc.py`, `audit_trail.py` | `milestones/checkpoints/check_m4.py` |
| **M5** | End-to-End: coupled 3-round workflow, capacity conservation & full hash-chain integrity | All 5 business modules + `db.py` | `milestones/checkpoints/check_m5.py` |
