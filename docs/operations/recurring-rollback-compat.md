# Compatibility rollback after recurring-schema migration

This compatibility baseline is an **application-only rollback target after**
the recurring migrations have been applied. It is not a pre-migration release,
does not apply migrations, and must never be selected for a database that has
not reached the exact Alembic head `d4e5f6a7b8c9`.

Before any use, the release procedure must perform a read-only schema preflight
that proves the target database is exactly at `d4e5f6a7b8c9`; an older head,
a missing migration, multiple heads, or an unknown revision is a stop. This
document is not deployment authorization and does not infer that any independent
production release is safe.

This document does not establish an approved compatibility rollback launcher or
execution lifecycle. Any such mechanism requires separate design, review, and
approval; this baseline remains a stop until then.

The gate is strict: read the complete `alembic_version` relation and proceed
only when it contains exactly one row whose `version_num` is `d4e5f6a7b8c9`.
Any other result must block selecting or starting this baseline; it must not be
treated as a downgrade path or an invitation to run the migrations.

At that schema, the baseline preserves annual scheduled rows and conditional
obligations. It does not create, update, delete, confirm, or value either record
type. Annual rows and conditional obligations are returned only as explicit
non-numeric forecast exclusions, so the safe daily limit remains unavailable
when an affected expense occurs before payday.
