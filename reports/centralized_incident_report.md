# Centralized Incident Report

## Why This Exists
Three dashboards signal overlapping failures. This report merges them into one queue so responders do not bounce between tools.

## Dashboard Snapshot
- app_observability: 55 alerts, 5 unique incidents
- customer_experience_watch: 44 alerts, 7 unique incidents
- payments_command_center: 29 alerts, 5 unique incidents

## Context Switching Impact
- Raw alerts across dashboards: 128
- Unique incidents after aggregation: 7
- Estimated switches without aggregation: 128
- Estimated switches with centralized report: 8
- Switches avoided: 120
- Time recovered: 660 minutes (11.0 hours)
- Deep-work blocks recovered (25 min): 26.4

## Duplicate Signals (Cross-Dashboard)
- 1. TimeoutError: tax service timed out after 3.2s in eu-west | alerts=43 | dashboards=app_observability, customer_experience_watch, payments_command_center
- 2. RuntimeError: inventory race condition: reserved -1 units for sku | alerts=31 | dashboards=app_observability, customer_experience_watch, payments_command_center
- 3. PermissionError: payment risk engine soft-declined transaction | alerts=21 | dashboards=customer_experience_watch, payments_command_center
- 4. RuntimeError: inventory lock wait timeout | alerts=14 | dashboards=app_observability, customer_experience_watch, payments_command_center
- 5. ValueError: currency mismatch: expected USD, got US$ | alerts=13 | dashboards=customer_experience_watch, payments_command_center
- 6. ConnectionError: tax endpoint returned malformed chunked response | alerts=4 | dashboards=app_observability, customer_experience_watch
- 7. KeyError: 'credit_band missing from customer profile' | alerts=2 | dashboards=app_observability, customer_experience_watch

## Unified Incident Queue
### 1. TimeoutError (critical)
- Incident key: `TimeoutError|tax service timed out after #s in eu-west|tax_service`
- Alerts collapsed: 43
- Dashboards collapsed: app_observability, customer_experience_watch, payments_command_center
- Orders impacted: 21
- Suggested owner: Platform

### 2. RuntimeError (critical)
- Incident key: `RuntimeError|inventory race condition: reserved -# units for sku|inventory_service`
- Alerts collapsed: 31
- Dashboards collapsed: app_observability, customer_experience_watch, payments_command_center
- Orders impacted: 22
- Suggested owner: Inventory

### 3. PermissionError (high)
- Incident key: `PermissionError|payment risk engine soft-declined transaction|payment_service`
- Alerts collapsed: 21
- Dashboards collapsed: customer_experience_watch, payments_command_center
- Orders impacted: 16
- Suggested owner: Payments

### 4. RuntimeError (critical)
- Incident key: `RuntimeError|inventory lock wait timeout|inventory_service`
- Alerts collapsed: 14
- Dashboards collapsed: app_observability, customer_experience_watch, payments_command_center
- Orders impacted: 9
- Suggested owner: Inventory

### 5. ValueError (high)
- Incident key: `ValueError|currency mismatch: expected usd, got us$|payment_service`
- Alerts collapsed: 13
- Dashboards collapsed: customer_experience_watch, payments_command_center
- Orders impacted: 9
- Suggested owner: Payments

### 6. ConnectionError (critical)
- Incident key: `ConnectionError|tax endpoint returned malformed chunked response|tax_service`
- Alerts collapsed: 4
- Dashboards collapsed: app_observability, customer_experience_watch
- Orders impacted: 2
- Suggested owner: Platform

### 7. KeyError (medium)
- Incident key: `KeyError|'credit_band missing from customer profile'|process_order`
- Alerts collapsed: 2
- Dashboards collapsed: app_observability, customer_experience_watch
- Orders impacted: 1
- Suggested owner: Identity

## Workflow Recommendation
- Triage only from this centralized queue.
- Open source dashboards only after ownership is assigned.
- Keep one incident thread per incident key.
