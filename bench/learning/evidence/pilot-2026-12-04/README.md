# Published-module learning pilot — 2026-12-04

**No improvement was established. No learned policy was promoted and no LLM fine-tuning was enabled.**

This is a functional pilot on two published modules, with one predeclared repetition. It is not an experiment on whole unseen application projects. The separate final source bodies were not materialised or evaluated. Validation is consumed in the durable ledger; any later work must use fresh evaluation projects and families.

## Results

| Mode | Complete checked trials | Mean planning seconds | Paired planning speedup |
| --- | ---: | ---: | ---: |
| deterministic | 2/2 | 82.96 | 1.000× |
| retrieval | 2/2 | 87.34 | 0.952× |
| ranker | 2/2 | 81.75 | 1.005× |
| llm | 0/2 | 85.69 | — |

Failed LLM planning times are receipts, not successful speed comparisons. The complete-trial verdict includes fresh plan checking, independent generated-output validation and required inference accounting; raw plan checking is retained separately.

The ranker’s project-bootstrap planning interval was 0.955–1.057×. Retrieval supplied no law used by a selected plan. Every selected plan had zero steps; the selected plan packets were byte-identical across modes within each module (see `selected-plan-identities.json`). The runtime measurements nevertheless varied enough to trip the conservative regression gate on bulk-builders: retrieval measured 14,056 ns and ranker 14,934 ns against deterministic 12,811 ns. These measurements do not establish an algorithmic slowdown from learning: the selected programs have the same checked plan. They do show why this small, single-repetition pilot cannot support a performance claim.

Both LLM trials rejected the pinned `gpt-6.1-sol` model with `model_not_in_accessible_catalog`. No model usage receipt was available, so their costs were left unknown and both trials failed. Their checked fallback plans were not counted as successful LLM trials.

## Frozen setup and cost

- Compiler: distribution `1f03068349c8c8da4bfd8e1703b1557bf4f64596`, SHA256 `5c54195d885dacfb8282b7607a74f0cbf6b8f2c0ba9279edfe425696bdbf33ba`; exact source pins/build flags in `compiler-provenance.json`.
- Benchmark implementation: planner `abd2809ff7248f8beecdcb234309278b0470d9dc`; full source fingerprint and client versions in the frozen environment.
- Freeze: `4035581b7590a712ba8c8c5ecd89605a9615388d6bc45a9ba45368e01083c3b9`.
- Five existing search settings were calibrated on two development modules. All ten trials checked successfully. The declared runtime-first criterion selected quick search with semantic budget 64.
- Each trial: 120 seconds complete planning, 2,048 shared compiler requests, two recipe workers, the same planner memory/storage limits. Search receives 45% and profiling 35% of the deadline. Instrumentation overhead is included.
- Training: 44 checked rows, two positive structural labels, 195.42 seconds collection/fitting, 42,864 bytes trajectories/model/retrieval. These labels do not certify runtime improvements.
- Shared cold discovery-index preparation: 94.70 seconds, reported separately for amortisation. Private indexes are independent COW clones on this host; logical/allocated byte reports are not unique physical-storage measurements.
- Inference records include calls, elapsed time, input/output/cached tokens when supplied. ChatGPT-account dollar rates are unavailable and remain null. Provider-rejected calls have unknown token use rather than an invented zero.
- Host/compiler-meter toolchain: `host.json`. All failed attempts and sampled storage receipts remain in the exported evidence.
- Separate development/provider controls: `operator-control-costs.json` totals the recorded control calls, known input/output tokens and elapsed time. These are reported separately from the frozen online comparison and are not treated as free model setup.

## Controls and limitations

The 379-test planner suite passed. Sixteen focused isolation/budget/repair tests passed against the freshly source-built compiler. A scripted invalid proof was rejected, repaired, and freshly checked as a complete plan. The wheel included the native meter source and bootstrap adapter. Raw validation logs are in `checks/`.

An earlier real-model control produced a checked typed law. Its preliminary recorded model label was not independently verified and establishes no model-identity or continued-availability claim. After the held-out provider rejection, a separate available-model control using `codex-auto-review` also returned a law that was independently checked. Later bounded preflight attempts with that model produced malformed nested JSON and were rejected. All of these controls are retained, including failures; none is held-out effectiveness evidence. A configured model name and a single earlier successful request do not establish continued availability or reliable proposal formatting.

The new `check_provider.py` smoke command exists to expose access/format/checker failures before allocating another study. A successful preflight must precede future preparation. The current validation was not rerun or relabelled as a successful comparison after discovering the provider issue.

## Evidence

`frozen-pilot/` contains the manifest, exact frozen settings, fitted model, retrieval closure, training/calibration outcomes, all eight validation trials, checker attempts, provider errors, and fresh-process runtime samples. Large files use deterministic gzip; `inventory.json` hashes the original bytes. Rebuild private indexes and generated programs from the pinned source. The durable `../../evaluation-ledger.sqlite` remains separate from disposable run outputs.

Future acceptance requires fresh whole projects and transformation families, at least three projects and three predeclared repetitions, an active learned mechanism, and the stated nonregression/improvement gates. Stabilise the provider and collect richer trajectories before considering LLM fine-tuning.

## Integrated verification

Distribution main revision `f31ddfef783e89e132033f99ade0972cb35ae027`
passed [all 21 CI jobs](https://github.com/siliconjungle/ink-lang/actions/runs/47261827441),
including the final aggregate coverage gate and the new benchmark isolation,
budget and real proof-repair checks. `ci.json` retains the complete job/step
receipt. The distribution pins implementation
`abd2809ff7248f8beecdcb234309278b0470d9dc`; later planner commits add evidence,
documentation and the separate provider smoke command. The `ink_planner`, `tests`
and package configuration bytes remain identical to that tested implementation.
