# Managed service change checklist

Run this checklist whenever a managed service is added, removed, replaced, or materially changes how customer data is processed.

1. Add or update the corresponding row in [subprocessors.md](subprocessors.md), including purpose, fixed-vocabulary data categories, region, EU option, vendor retention, zero-retention availability, DPA status, and added date.
2. Update [data-flow.md](data-flow.md) for every path that touches the service, including storage location and subprocessors touched.
3. Update the DPA annex or the relevant DPA section if the data categories changed.
4. Notify existing pilots by email within 30 days when the change affects their data processing, region, retention, or enabled integration.
5. Record the date in the register after the change is approved and the vendor terms are confirmed.
6. Link the PR that implements the change and includes this completed checklist.
