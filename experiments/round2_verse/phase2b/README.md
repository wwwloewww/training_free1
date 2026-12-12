Phase 2B stopped at Gate 2B-0
============================

The first new architecture acceptance run failed in the IMO test class setup:
the restored private CSVs were assigned to engine UID 20001, while the offline
CPU image runs as container UID 10001, whose mapped host UID differs. Reading
the first CSV raised `PermissionError`. Twelve new base contracts passed; the
nine IMO contracts and full coordinator fixture did not execute.

The failed source snapshot and complete original output are preserved in the
private OSS archive linked from the lightweight acceptance report. The defect
is intentionally retained in the submitted implementation: the specification
requires stopping after a failed prerequisite, without fixing and rerunning.

No real provider was instantiated, no model credential was read, no production
ledger was created, and no 2B-1/2B-2/2B-3 episode ran. A zero-byte
`smoke_g.diff` delivery placeholder does not represent a completed outer-loop
observation. The new coordinator is unvalidated for model execution.

`STOP_LOSS.json` in the private continuation directory blocks new experiment
preparation and submission. The published failed acceptance also blocks a fresh checkout.
Gate receipts are mandatory before constructing any real
provider. An environment variable cannot grant that authority. Resumption or a
new test attempt requires explicit human review; do not remove the stop record
or reinterpret the original failure as a pass.

Storage-only history audits, evidence readback, scoped cleanup and delivery are
allowed to finish. A separately named delivery CPU worker can use exact,
short-lived object GET capabilities and OSS CLI to hash old opaque bodies; it
has no test/model entry point and removes each temporary copy after hashing.
Historical stages and the user attachment remain untouched.
