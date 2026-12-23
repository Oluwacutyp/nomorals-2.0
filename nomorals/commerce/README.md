# Commerce department

Complete corporation: catalog/storefront, payments/subscriptions,
parallel dunning, cart recovery, counted stock, tax, logistics,
marketplaces, price history, loyalty, support, reconciliation,
analytics, durable store (atomic fsynced JSON, batch writes,
unknown-key preservation, load report).

- Department surface: `nomorals.commerce.department`
  (`python -m nomorals.commerce.department <action>`).
- Dunning charges in parallel lanes and persists once per tick;
  price-history checks and cart due-steps run parallel (per-cart FIFO).
- Learning: `record_commerce_outcome` (charged=success,
  failed=failure, no-key=denied access path).
- Sizing: `NM_COMMERCE_WORKERS` / `NM_COMMERCE_OWNER_RESERVE`.
- Tool surface spec: `TOOL_SPEC` in `department.py`
  (`commerce_department`, handler `run_commerce_department`).
  Not registered here by design.
