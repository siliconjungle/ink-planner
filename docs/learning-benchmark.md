# Reproducible learning benchmark

`ink-learning-benchmark` runs the real compiled planner, ordinary proof checkers,
JavaScript emission and independent reference/complete-call measurement. It is a
maintained experiment, not a production search policy or a claim of improved
compiler performance. LLM fine-tuning is deliberately absent.

## Four configurations

| Configuration | Additional mechanism |
| --- | --- |
| `deterministic` | Existing compiled planner with the best completed development configuration |
| `retrieval` | Reuse previously useful, checked training knowledge; fresh checking in every new source |
| `ranker` | Retrieval plus a fitted small logistic frontier ranker |
| `llm` | Retrieval/ranker plus a pinned Codex model proposing an equation, with one repair after checker rejection |

The small ranker is trained on **training-only** source-bound trajectories. Its
label is membership on the path to the lowest structural-cost checked state.
That is a search label, not a claim about generated-program speed. Runtime
performance is measured separately. Priority adjusts already checked frontier
states; it does not acquire recipe, inner proof-search or admission authority.
The previous removed production learned-policy flags remain removed.

LLM requests contain a complete selected function obligation, exact free sorts
and the transitive source definition context. Source is not silently truncated.
Each proposed or repaired law is checked, and its use is checked again as part
of the full plan. The LLM has no permission to invent premises. Tool use is
disabled in the Codex client and detected tool events invalidate a trial.
Authentication uses an existing Codex login; no API key is copied into artifacts.
The model identifier and client version are captured before evaluation. Hosted
model sampling is not bitwise reproducible: retain the actual returned candidates
and receipts for independent proof replay.

## Data isolation

The manifest records complete declared module graphs, exact file identities,
project identities, transformation-family labels and separate workload hashes.
Projects, families, private source contents and workloads cannot cross splits.
Relative imports outside the declared graph are rejected; fixed standard
libraries are shared dependencies bound by the compiler. Family labels and
whole-project scope require human review; a string label does not prove semantic
independence. Public source may already have appeared in a foundation model's
pretraining. This protocol establishes experimental separation, not knowledge
of a model provider's training corpus.

- **Train:** collect checked trajectories, retrieve useful proofs and fit the ranker.
- **Development:** compare existing quick/balanced/thorough/exhaustive-parent
  configurations under the same total limits and freeze the strongest completed
  setting by generated runtime, then planning time. Keep all rejected settings.
- **Validation:** a single comparison of the frozen four configurations.
- **Final:** a separate, unopened evaluation. It cannot run until whole-project
  validation passes. Do not use it for implementation edits or model selection.

The durable SQLite ledger atomically consumes a validation/final cohort **before**
its source is opened, including failed or crashed runs. Project/source/family
exposures also prevent bypass by renaming a cohort. Keep one ledger outside the
per-run output directory. If an evaluation influences an edit, promote it to
training/development and register genuinely new projects/families for evaluation.
A local owner can delete the ledger: use an independent evaluation service when
stronger access control is needed. The local protocol is auditable, not a
cryptographic blind-test guarantee.

## Budgets and measurements

Each configuration receives the same complete planning deadline, shared compiler
request limit, worker count, planner-memory limit, storage allowance and maximum
inference allowance. Compiler requests from recipe subprocesses and streamed
proof sessions share one counter. A small native meter avoids Python startup for
every request. The planner still sees the real compiler path/hash, preserving
compatible existing measurement identities. Meter overhead remains included in
the reported planning time; do not describe it as uninstrumented production
latency. The benchmark records its meter's source and binary identities.

The clock starts before private-store creation, model loading, retrieval, LLM
setup, proof checking, test-time profiling, final selection and JavaScript
emission. Search receives 45% and test-time measurement 35% of the total deadline;
the remainder covers setup, publication and finalization. The outer deadline
still enforces the total. Three profiling processes retain the existing selection
policy. Failed/timed-out probes retain the normal baseline and remain visible in
the planner receipt.

All modes use the same immutable base publication. Only authenticated membership
metadata, a private independent SQLite index and newly authored objects are
writable. Proof objects use a read-through adapter and still undergo canonical
identity and membership checks. Existing observations are read through too.
Never hardlink an index or publish into the base store. APFS COW clones are made
under a consistent SQLite read view; other platforms use SQLite backup. Report
logical bytes and allocated upper bounds separately: shared-extent unique
physical storage is unknown.

Temporary directories are redirected into the owned trial workspace. Storage is
sampled every two seconds and exceeding the observed allowance stops the trial;
short-lived peaks can be missed and the true peak remains unknown. Python hash
and proposal seeds are fixed, and mode order rotates across projects/repetitions.

Measurements retain checked-plan completion, improving checked plans, complete
planning time, failed attempts, compiler requests, proof-repair failures, storage,
LLM calls/tokens and measured inference time. ChatGPT-account dollar charges are
not exposed by the CLI; they are `null`, not zero. Record invoice pricing if a
provider supplies it rather than inventing a rate.

Generated programs run in three fresh Node processes using the existing
complete-return-value adapter. Independent reference-evaluator results validate
outputs and input preservation before and after timing. Evaluation workloads are
not supplied to the planner/LLM. Ordinary test-time profiling is permitted and
charged; this pilot does not claim disjoint profiling/evaluation input supports
for small finite types. Refinements, state histories and unsupported transfer
shapes must decline explicitly rather than becoming fake successful rows.

Bootstrap comparisons resample **projects**, not individual timing samples.
Failures are retained; they cannot masquerade as low latency. A release requires
at least three whole unseen projects, three predeclared repetitions, a real active
mechanism, no checked-success/runtime regressions, and either higher checked-plan
success or at least 10% complete-planning improvement with a project-bootstrap
lower bound above one. Runtime regressions over 2% reject the gate. No gate can be
passed merely by creating more laws or running an inactive model.

## Run

Use Python 3.12, Node, `cc`/SQLite headers, the pinned knowledge dependencies,
a compiler built from a recorded independent revision, and an existing Codex
login. Include both packages on `PYTHONPATH`. Prepare a reusable base discovery
index once, measure its setup separately, and report the common amortized cost.
Do not recreate a whole knowledge store for every configuration.

Before allocating a study, run the provider smoke control with the **same** model
identifier you will freeze. Local Codex configuration can contain a model that the
CLI account cannot access. The command must return a checked result; rejected
access, malformed replies or rejected laws are failures. The bounded control may
repair one malformed response. It is not effectiveness evidence.

```sh
export PYTHONPATH=planner:knowledge
python3 planner/bench/learning/check_provider.py \
  --compiler target/release/ink --model YOUR_PINNED_MODEL \
  --output build/provider-preflight
python3 -m ink_planner.learning_benchmark prepare \
  --manifest planner/bench/learning/pilot.json --compiler target/release/ink \
  --knowledge-root knowledge --output build/learning-run \
  --seconds 120 --compiler-requests 2048 --repeats 3 \
  --llm-model YOUR_PINNED_MODEL
python3 -m ink_planner.learning_benchmark train \
  --output build/learning-run --projects-root planner/bench/learning/pilot-projects
python3 -m ink_planner.learning_benchmark calibrate \
  --output build/learning-run --projects-root planner/bench/learning/pilot-projects
python3 -m ink_planner.learning_benchmark freeze --output build/learning-run
python3 -m ink_planner.learning_benchmark evaluate \
  --output build/learning-run --projects-root planner/bench/learning/pilot-projects \
  --split validation --ledger planner/bench/learning/evaluation-ledger.sqlite --repeats 3
```

The published pilot validation is already consumed in the committed ledger.
These commands describe the workflow; register fresh projects and families for a
new evaluation, and retain the same durable ledger. Offline replay of archived
packets is a reproduction check, not a new held-out comparison.

The committed pilot contains published complete Ink modules, not complete upstream
applications. Its reserved final entries are metadata only and are not
materialised. These need independently authored workloads and a module-graph
review before a new whole-project study. **The pilot cannot satisfy the unseen
whole-project acceptance criterion**, regardless of its numerical results.
The earlier nine-program corpus already informed implementation work and is
not reused as fresh evaluation data.

## Evidence and retirement

After a run, export bounded receipts with:

```sh
python3 planner/bench/learning/export_evidence.py build/learning-run \
  planner/bench/learning/evidence/YOUR_STUDY
```

The export retains frozen inputs, checked plan packets, attempt records, raw model
replies, usage receipts and runtime samples. Large receipts use deterministic gzip;
`inventory.json` hashes their uncompressed bytes. It excludes private indexes,
compiler temporaries and generated JavaScript. Rebuild those from the pinned
compiler/source inputs. Keep the evaluation ledger across experiments; it is not
a disposable per-run index. Publish source and compact receipts before retiring
task-owned build outputs under `storage-retention.json`.

## Published pilot

The [2026-12-04 pilot](../bench/learning/evidence/pilot-2026-12-04/README.md)
established no improvement: retrieval was inactive in selected plans, the ranker
showed no reliable planning gain, and the pinned LLM model was unavailable during
validation. All outcomes remain recorded. Final data stays sealed and LLM
fine-tuning remains disabled.
