# Independent clone/EAGAIN diagnosis

This directory investigates the Rev8 container-launch failure under the user's
separate instruction to determine its cause. It does not resume scientific
calibration, change any prior result or ledger, or authorize another phase.

All process/container execution is on Nebula Linux, CPU12 / 24GiB / GPU0, using
the original pytorch260 environment as an experimental control. The Mac only
edits/parses sources, signs bounded OSS objects, submits and reads task metadata,
and verifies archives. There is no model key, model call, benchmark input or
answer in the diagnostic bundle. Container work uses synthetic Python/true only.

The original Rev8 RoleRuntime is copied byte for byte. Its actor module is a
minimal diagnostic fixture that reports PID/UID/namespace and RLIMIT_NPROC.
The trusted engine namespace init gets a dormant SIGUSR1 hook; before activation
it retains the original signal.pause/default SIGCHLD behavior. Activation
installs SIGCHLD waitpid(WNOHANG) reaping in that same init without restarting
the namespace or changing mounts, roles, network settings or CPU allocation.

The designed comparison is: verify real overlapping role containers, induce
resource accumulation through repeated task exec, probe the original nproc256,
probe512 once as a diagnostic counterfactual if256 fails, then enable reaping
and retest the unchanged256 configuration with more exec and overlap cycles.
The512 probe is not a proposed production resource-limit change.

The actual execution is immutable in each run's source manifest. Worker status
is streamed to its exact OSS status object; complete snapshots/logs are archived
at run end. Task state is read from the platform CLI. The collector fully reads
the archive with OSS CLI, hashes every member, then reporting and exact cleanup
retain source and lightweight receipts. The final report must distinguish actual
completed work from design and preserve any failed or timed-out task status.

Entry points: `prepare`, `control submit`, `control poll`, `control collect`,
`finalize`, invoked as modules with this project's original `.venv/bin/python -B`.
Each run is unique; an uncertain submission is never automatically resubmitted.
