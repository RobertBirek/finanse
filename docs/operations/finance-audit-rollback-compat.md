# Compatibility rollback for the finance-audit schema

This branch retains the pre-audit interface and the pre-audit application as its
baseline. It backports the budget-version reads and writes, recurring-payment
resolution protections, and reconciliation-account retention needed to operate
on the new schema without discarding those records. It is a candidate, not an
approved release or a migration procedure.

The API and worker refuse to start unless `alembic_version` contains exactly
`f2a3b4c5d6e7`. The candidate must not migrate or downgrade the database. It
must not be used on an older schema or a later, unreviewed schema. The old
interface does not expose the new review queue, simulator, saved reconciliation
history, or controls to undo a saved occurrence decision; protected records
remain protected until the full release is restored. The previous overview's
historical-period balance behavior also returns in this fallback.

Before production use, independently review the exact commit and image digests,
prove the API and worker schema gates and the retained data invariants against
the target-schema snapshot, and rehearse the complete service switch and return
with the exact approved Compose configuration. Verify backups and an exact-ID
restore separately under `/deploy`. This file does not approve any production
read, image installation, service switch, or restore. If the schema, source,
images, or configuration differ from the tested values, stop and repeat review.
