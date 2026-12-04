# Inner-search and bridge-lemma evaluation, 4 December 2026

Neither prototype met the merge gate. Both remain opt-in research branches;
production main and the distribution's dependency pins are unchanged.

## Inner-search advice

The final Python 3.12.3 run produced a geometric-mean baseline/advised planning
ratio of **1.01823** (a nominal 1.8% speedup), with a 95% program-bootstrap interval of
**0.98666–1.06979**. The advisory premise-construction path ran 105 times across
the 27 advised invocations. Checked structural plan quality was equal on every
program, but the interval includes parity and the 10% merge threshold was not met.

The real-checker designed control found a useful later support proof in three
attempts, where ordinary search exhausted four attempts without finding it.
This demonstrates the interface, bounded ordinary lane and unchanged admission
boundary. It is not held-out speed evidence.

## Bridge lemmas

Two lemmas were derived with fresh checks, including independent U32 and U64
proofs. They are smaller intermediate observations used to retry the original
obligation, and both were then freshly checked and selected in another module.
The designed consumer can reduce its selected proof chain from five steps to
three. A false, canonically rehashed lemma was rejected.

On the held-out corpus, neither bridge was selected. Loading/checking the bridge
view yielded a geometric-mean planning ratio of **1.00823** (a nominal 0.8% speedup),
with a 95% program-bootstrap interval of **0.98072–1.05741**. Plan quality stayed
equal, but functional reuse on a designed example did not establish substantial
system-wide improvement.

## Measurement scope

The unchanged nine held-out entries of `ink-lang/bench/planning-corpus/corpus.json`
were verified against their frozen source hashes. Three balanced rotating-order
repetitions of baseline, advice and bridge-loading modes produced 81 samples.
The catalogue was a selected 42-law store plus installed automatic producers,
not the complete published knowledge store. Plan cost is a structural search
estimate, not measured application runtime. Three repeats give limited precision;
the run establishes neither a reliable improvement nor universal parity.

Each interval includes complete semantic-planner command startup, model
preparation, discovery, checker processes and final replay. Common source-to-core
export is outside the interval. Bridge discovery itself is additional preparation
cost; excluding it cannot support a net-positive claim in this negative result.
No background workers were stopped to isolate the measurements.

The final scorer and planner file hashes, exact compiler binary hash, interpreter
version, source hashes and raw samples are in
[`heldout.json`](evidence/inner-search-2026-12-04/heldout.json). Real-checker controls
are in [`integration.json`](evidence/inner-search-2026-12-04/integration.json).
The available frozen compiler binary was used unchanged for all modes; these are
not measurements of a newly built main compiler. Backend or generated-runtime
correctness is not proved by these checks.

An earlier exploratory run used macOS Python 3.9.6, below the package's supported
version. It was superseded by this Python 3.12 run and is excluded from the final
reported estimates. Both runs failed the merge criterion.

The next useful experiment needs a catalogue of recurrent proof failures and
intermediate statements with reuse beyond this designed map-composition family.
The measured data supports retaining the interfaces for research; it does not
support enabling or merging them as a demonstrated optimisation improvement.

## Validation

All 371 planner tests passed in a minimal standard-layout source snapshot with
Python 3.12.3, the supplied compiler, python-sat==1.9.dev5 and the pinned ABI
consumer files. Twelve focused knowledge tests and the real-checker integration
controls also passed. The final measured, tested and published planner source
hashes agree; see [validation.json](evidence/inner-search-2026-12-04/validation.json).
Earlier standalone-layout runs exposed missing sibling fixtures and SAT
dependencies; those setup problems were resolved before this final test run.
