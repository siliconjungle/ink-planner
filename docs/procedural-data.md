# Exact finite procedural word proposals

`ink_planner.procedural_data.propose(words)` proposes ordinary word recipes for
raw, affine, linear-recurrence, xor/shift-recurrence and periodic data. Generator
algorithms live in `ink-knowledge/libraries/procedural_words.ink`, not in the
language kernel or runtime profitability controller. The library uses existing
List/Buffer iteration and wrapping word operations; no executable-core type,
primitive, loop bound or mathematical law was added.

Recipe tags are 0/raw (`tag,count,words...`), 1/affine (`tag,count,seed,step`),
2/linear (`tag,count,seed,scale,offset`), 3/shift
(`tag,count,seed,left,right,last`), and 4/periodic
(`tag,count,period,period-words...`). Shift parameters are 1..31; period is
positive and must equal its declared payload length. The output is capped at
1,048,576 words and the caller's maximum. Malformed formats and resource limits
return the source codec's explicit error values. This private format does not
change application wire ABIs or snapshots.

Every proposal is compared against the complete original word sequence after a
cheap rejecting prefix. Defaults bound proposals to 256 (maximum 4,096), periods
to 64 (maximum 256), and complete equality work to 8,388,608 word visits (maximum
67,108,864). Exhaustion retains the exact raw baseline. Samples/fingerprints
never admit a recipe. The independent Python regenerator is a proposal check,
not a substitute for replay of the actual Ink decoder.

The recurrence implementation currently allocates an iteration list in addition
to its output buffer. Artifact/startup/memory measurements must charge it. No
representation/ownership permission follows from the generator name, recipe,
content hash, observed size or successful type checking.

Current integration tests compare complete outputs, wrapping values, malformed
inputs, limits and exact snapshots on reference/native Rust/JavaScript/Rust-Wasm.
The distribution fixture includes a separate eligible GPU control; CPU-host
codec execution is not device codec coverage. Larger-domain tests and the full
GPU check remain acceptance work where not yet executed.

The distribution's `bench/four-expansions` measures complete unchanged modules,
all provider modules and metadata, startup, warm calls and reported RSS. Complete
finite checks bind each proposed generator to its actual checked literal site;
shared generator code still creates a fresh owned List on every evaluation.

For an explicit shipping-size objective, run:

```sh
PYTHONPATH=planner:knowledge python3 -m ink_planner.data_image_selection \
  --compiler target/release/ink --source assets.ink \
  --library knowledge/libraries/procedural_words.ink \
  --objective gzip-9 --output build/assets-size
```

This bounded offline search builds ordinary JavaScript and at most 32 proposed
packets through the compiler. It selects a strict improvement in complete raw
bytes or the sum of independently gzip-9 encoded files. Main module, every
provider and every metadata sidecar are priced. A tie, missing candidate cost or
failed optional candidate retains the ordinary baseline. The original source and
public interface remain unchanged. The `bundle` directory contains exact copied
emitted bytes; `selection.json`, replay packets/generators and unselected builds
remain outside that shipping bundle. The receipt binds compiler/source/library
identities and every selected filename/content/objective byte count.

This is a size objective only. Build/discovery times are recorded as single
observations; startup, execution latency, heap and RSS are unpriced by this
selector. Smaller bytes do not authorize a faster-execution claim. Complete
finite source checking also does not prove the emitter or JavaScript engine.
No runtime probe, learning rule or production default is introduced.
