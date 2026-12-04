# Bounded inner-search advice and reusable bridge lemmas

This is an opt-in research prototype. It is separate from the compiled Ink goal
that orders already admitted outer-frontier states. It does not schedule recipe
families, alter final measured selection or grant a mathematical premise.

## Inner premise search

```sh
ink-plan --compiler /path/to/ink --core program.core.json \
  --snapshot /path/to/knowledge/store/snapshot.json --inner-advice \
  -o selection.json
```

After the ordinary rewrite attempt fails, the planner constructs alternative
proofs of its premises. `InnerAdvice` receives the current equation, matching
supporting laws and their arguments, source-site premises, remaining checker
budget and bounded previous attempt outcomes. Original site facts are supplied
only while that function's syntax has not been rewritten. Later sites receive no
speculated facts. Every complete application chain still replays against the
original checked module.

Half the existing 4,096 construction-work allowance is reserved for ordinary
premise search; the other half is available to advice. Unique proof slots
alternate between ordinary and advised candidates, with Normalize retained first.
This is a bounded proof-construction lane, not a promise to reproduce the result
of an unlimited baseline search. The global checker-attempt/time budgets remain
shared and unchanged. Hostile advice cannot suppress the ordinary lane.

The default ranker prefers fewer unestablished conditions and lower estimated
construction work. Past rejection is a failed whole-proof attempt, not evidence
that a supporting theorem is false. A captured JSON linear model can replace
the default weights:

```json
{"schema":1,"weights":{"conditions":4,"known_conditions":-4,"estimated_work":0.01,"accepted":-1,"rejected":1}}
```

Pass `--inner-advice-model weights.json` with `--inner-advice`. Supported features
are `conditions`, `known_conditions`, `steps`, `estimated_work`, `accepted`,
`rejected` and `remaining_checks`. Models are at most 8,192 bytes and weights
must be finite numbers of magnitude at most one million. Fitting is external;
no implicit training or model update changes an active compilation.

Retrieval is bounded to 16,384 laws, 256 matching applications and a two-million
byte estimate of index keys. History retains 256 law outcomes. Ranking stops on
overlarge term walks or a cooperative 20 ms query deadline and retains ordinary
order. These are opportunity limits, not hard process/RSS or real-time bounds.
The immutable model content and optional support view are bound into plan-cache
identity. Every cache hit still replays the selected proof closure.

## Bridge discovery

The companion `ink-knowledge` producer `producers.bridge_lemmas` consumes a frozen
pure obligation, its typed parameters, premises and optional definition context.
It extracts smaller mismatching observations under common operators, then searches
intermediate expressions by composing existing laws. It never exports open local
binders. Canonical parameter names allow reuse across differently named functions.

Each candidate is independently admitted with `knowledge-check`. Requested U32
and U64 variants are separate conjectures and receive independent checks; a proof
at one width is never transported as authority at another. The producer retries
the original obligation using the checked intermediate lemmas and ordinary
congruence. Its receipt records that retry's actual result.

```sh
python3 -m producers.bridge_lemmas --compiler /path/to/ink \
  --core discovery.core.json --obligation obligation.json \
  --knowledge selected-knowledge --width U32 --width U64 --output bridges
ink-plan --compiler /path/to/ink --core another-module.core.json \
  --snapshot selected-knowledge/store/snapshot.json \
  --support-view bridges/view.json -o selection.json
```

`obligation.json` contains `params`, `conditions` and `goal` (`from`/`to`), as in
the pure entries exported by `emit-contract-obligations`. When extracting such an
entry, include the export's `definition_context`; omitting source definitions
cannot establish their meaning. `tests/inner_advice_bridge_integration.py` also
constructs exact goals directly from actual emitted semantic bodies.

The support view is freshly checked in the consuming module and then incorporated
into ordinary authenticated proposal transport. Source definitions and nominal
types remain context-bound. Proof compression does not authenticate a foreign
language translation or establish backend correctness.

The producer acquires at most 1,024 laws through 64 typed operation queries. Its
default search has three steps, 128 candidate expansions and a one-second
cooperative search window per subgoal; it retains at most two million estimated
serialized search bytes. Independent checker calls have a 30-second timeout and
a shared default limit of 32 candidate attempts. Search remains incomplete.
This first producer composes pure equalities; it does not synthesize arbitrary
loop invariants, machine-integer range bridges or state/action induction schemes.

## Evaluation

Run the real-checker controls with both matching development packages on
`PYTHONPATH`:

```sh
python3 tests/inner_advice_bridge_integration.py --compiler /path/to/ink \
  --output build/inner-advice-bridge-integration
python3 bench/inner_search.py --compiler /path/to/ink \
  --distribution /path/to/ink-lang \
  --knowledge build/inner-advice-bridge-integration/base \
  --support-view build/inner-advice-bridge-integration/discovered/view.json \
  --output build/inner-search-heldout --repeats 3
```

Use Python 3.10 or newer. The held-out runner checks the nine unchanged held-out
source hashes from `ink-lang/bench/planning-corpus/corpus.json`; compact-set stays
excluded as development data. It uses a selected 42-law catalogue plus installed
automatic producers, not the complete published knowledge store. Baseline, advice
and additional bridge knowledge are measured independently in balanced rotating
order. Source-to-core export is common and outside the interval; each timed
command includes Python startup, preparation, discovery, checker processes and
final replay. The bridge-discovery preparation cost is additional and must be
amortised before claiming a net benefit.

The acceptance gate requires unchanged or better checked structural plan quality
for every program, actual mechanism use, at least 10% geometric-mean complete
planning improvement and a 95% program-bootstrap lower bound above parity.
Designed functional controls do not satisfy that performance gate. The retained
evaluation report records unsuccessful results as well as reuse successes.

Final results and the decision to leave main unchanged are in
[the evaluation report](inner-search-evaluation.md).
