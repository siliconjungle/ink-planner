# Physical execution lifecycles

The existing representation/compiled-plan selector accepts an opt-in schema-2
profile with kind `ink-execution-lifecycle-v1`. This extends its measured phase
ranking; it is not another proof checker, runtime probe or semantic cost model.
The selected artifact still passes the ordinary source/plan/bridge checks.

Each `variants` key is the existing exact measurement identity. A variant contains
`resources` and ordered `steps`. Physical allocation IDs are shared by every use
of a resident buffer. A use is not an allocation or an upload. Transfers are
explicit steps; a host-only step cannot consume a device allocation directly.
All allocations must be released, and allocation identities cannot be recycled
to conceal overlapping lifetimes.

The top-level keys are exactly `schema`, `kind`, `preparation`, `variants` and
`buffer_limits`. Preparation is `cold` or `prepared`. Required boundary roles are
`check`, `compile`, `setup`, `compute`, `output` and `teardown`. Additional roles
are `convert`, `transfer`, `dispatch` and `release`. In a prepared boundary,
checking/compilation may have explicit zero counts; missing roles are not zero.
This declaration does not authenticate a cached program or discharge its proofs.

Each step has exactly `id`, `role`, `domain`, `phase`, `count`, `uses`, `allocate`
and `release`. Domains are `host` and `device`. Resource descriptors have exactly
`domain` and `bytes`; unknown bytes use JSON null. IDs and unbound phase names
are ASCII identifiers (`A-Za-z0-9:_-.`). A bound phase must fit 128 characters,
leaving 63 characters for its unbound name. Steps may repeat up to 1e9 times.
Repeated steps can allocate only private temporaries released in the same step;
persistent inputs/destinations are allocated once and reused explicitly.

`ink_planner.execution_lifecycle.expand(profile, plans, baseline)` returns phase
frequency maps and a disclosure receipt. Limits are 32 variants, 512 steps and
256 allocation IDs per variant, and 4,096 distinct bound phases. CLI input-byte
limits apply in addition. Unknown fields, leaked/reused allocations, unavailable
inputs and unsupported cross-domain uses reject the profile.

Every measured phase is prefixed by SHA256 of the complete canonical physical
schedule and preparation boundary. Acquisition publishes ordinary immutable
observations with `phase_workload(workload, bound_phase)`. A changed count,
lifetime, allocation size or preparation boundary therefore needs new compatible
observations. The hash associates measurements; it grants no equality or
correctness authority. Candidate frequencies can differ: for example, one
resident upload can serve many dispatches while another strategy uploads per
call. Stage contexts have distinct phase IDs, so unrelated costs are not pooled
under a convenient kernel name.

The existing selector sums the measured complete phase costs with each
candidate's own frequencies. It retains the baseline when a required phase is
missing. Schema 2 always applies the existing empirical sample-extrema guard and
requires at least three samples per required phase; this is conservative observed
evidence, not confidence or extrapolation. Migration phases additionally bind
both schedules and the checked bridge phase using `migration_phase`.

Buffer peaks include allocations before a step's releases. Repeated uses of one
owner do not add bytes; distinct overlapping allocations do. Optional
`buffer_limits` constrain the declared physical host/device transport buffers.
Unknown sizes cannot meet those limits. These counts exclude allocator overhead,
host object representations and process RSS. They must not be presented as total
memory measurements. The selector's measured `memory_limit` constraint remains
separate, and timings remain scoped to their acquisition boundary.

Parallel work must be acquired as a complete measured execution region, including
its actual overlap. Adding isolated kernel times does not measure a parallel
critical path. Schedule export from runtime, complete-history acquisition,
held-out decisions and workload benchmarks remain required integration work.
The policy tests alone establish no speedup and enable no new default choice.

## Runtime recording import

`ink-runtime` exports `EXECUTION_RECORDER_JS`, the standalone explicit offline
region recorder. `createExecutionRecorder` takes a scope, preparation boundary
and a monotonic BigInt nanosecond clock. Its `region` method runs exactly the
requested synchronous/asynchronous callback and records a nonoverlapping complete
region. Regions declare actual resource owners/uses/releases; aliases refer to
one owner. Failure invalidates the recording. It performs no plan search,
speculative invocation or automatic backend change.

`finish({elapsedNs})` includes an explicit recording/dispatch-overhead phase so
all gaps between callbacks are charged and phase samples sum to the complete
elapsed boundary. A missing boundary, leak, reused allocation, overlapping async
region or backwards clock rejects. Prepared checking/compilation have explicit
zero counts. Known transport allocations can use exact bytes; opaque private JS
carriers use null. These are disclosed owner lifetimes, not garbage collection
or total heap bounds. Process RSS remains a separate measurement.

`ink_planner.execution_recordings.import_recordings` bounds and validates a whole
acquisition, rejects changed scopes/lifetimes and incomplete elapsed/phase
coverage, and produces the ordinary schema-2 profile and immutable observation
objects for `representation_selection.rank`. The acquisition binds scope to
actual generated artifacts, compiler/runtime/driver and the declared workload;
the importer does not turn that provenance into a semantic witness. Only actual
checker-admitted candidates may be executed or selected. A changed workload or
preparation boundary cannot borrow these prices. Missing observations still keep
the existing baseline.

The distribution's `bench/four-expansions/execution_probe.py` connects this path
to real separate-library and whole-source CPU controls, cold builds, exact
complete results and fresh held-out processes. This initial consumer does not
export device-resident allocation events or price GPU transfers/dispatch.

## Actual logical WebGPU buffer lifetimes

Compute hosts accept the explicit `profileAllocations: true` option. The engine's
`allocationTrace()` returns detached bounded data after requested execution;
ordinary execution leaves tracing disabled. Actual buffer creation/destruction,
staging and scratch use unique private numeric identities. Binding aliases do
not create allocations. Concurrent resident owners remain distinct. Device
objects and source/host values never appear in the trace. The trace is limited to
256 allocations and 512 events; overflow invalidates profiling while execution
and cleanup continue normally. Read the final trace after closing the engine.

`runtime/hosts/device-execution-lifecycle.mjs` provides an opt-in region recorder
using the same host monotonic clock. It executes every supplied body once,
rejects failed/overlapping acquisition, requires a complete valid closed trace,
and splits actual elapsed intervals at allocation/destruction events. Explicit
`engine.setAllocationRegion(id)` attribution at each measured body keeps equal
clock ticks at region boundaries unambiguous. The recorder rejects missing or
incorrect attribution rather than guessing a lifetime context. It prices
all setup/compute/output/teardown regions and gaps; source checking/compilation
can be excluded only with an explicit prepared boundary. Temporary lifetimes
retain their real order, rather than all being charged as simultaneous peak
allocations. The resulting existing recording schema imports through
`execution_recordings.import_recordings` and uses the existing offline guard.

These are logical live WebGPU buffer bytes, not actual physical device residency:
WebGPU may defer reclamation and shader/driver allocations are opaque. Private
host heap stays null and process RSS stays separate. A device-allocation budget
therefore constrains declared logical buffers only. Host-clock region times also
include synchronization and transfer work; they are not GPU timestamp queries.
No tracing API selects a backend, runs an extra invocation, invents missing costs
or supplies source equalities. The real-browser acquisition in the distribution's
`bench/four-expansions/device_lifecycle_probe.mjs` explicitly compares CPU,
resident-device and host-materialized-per-iteration strategies on complete exact
outputs, then evaluates choices on held-out inputs.
