"""Opt-in exact full-artifact size selection for unchanged JavaScript modules.

The compiler checks each candidate's complete finite values. This planner prices
all emitted files, including providers and metadata. It makes no latency choice.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

from .data_images import produce

MAX_FILES = 130
MAX_ARTIFACT_BYTES = 64_000_000


def sha(data):
    return hashlib.sha256(data).hexdigest()


def measure(directory, objective):
    if objective not in ('raw', 'gzip-9'):
        raise ValueError('artifact objective must be raw or gzip-9')
    files = sorted(directory.iterdir())
    if not 1 <= len(files) <= MAX_FILES:
        raise ValueError('artifact file budget')
    inventory, total, cost = [], 0, 0
    for path in files:
        if path.is_symlink() or not path.is_file():
            raise ValueError('artifact must contain regular files only')
        if total + path.stat().st_size > MAX_ARTIFACT_BYTES:
            raise ValueError('artifact byte budget')
        data = path.read_bytes()
        total += len(data)
        if total > MAX_ARTIFACT_BYTES:
            raise ValueError('artifact byte budget')
        size = len(data) if objective == 'raw' else len(gzip.compress(data, compresslevel=9, mtime=0))
        inventory.append(dict(path=path.name, bytes=len(data), sha256=sha(data), objective_bytes=size))
        cost += size
    # The binding includes names, contents and objective; no payload-only price.
    binding = sha(json.dumps(dict(objective=objective, files=inventory), sort_keys=True, separators=(',', ':')).encode())
    return dict(objective_bytes=cost, raw_bytes=total, files=inventory, binding=binding)


def select(compiler, source, library, output, *, objective='gzip-9', candidates=32,
           budget=256, timeout=120):
    if objective not in ('raw', 'gzip-9'):
        raise ValueError('artifact objective must be raw or gzip-9')
    if (type(candidates) is not int or not 1 <= candidates <= 32
            or type(budget) is not int or not 1 <= budget <= 4096
            or type(timeout) is not int or not 1 <= timeout <= 300):
        raise ValueError('artifact selection budget')
    compiler, source, library, output = (Path(p).resolve() for p in (compiler, source, library, output))
    identities = {str(p): sha(p.read_bytes()) for p in (compiler, source, library)}
    output.mkdir(parents=True, exist_ok=False)
    builds = output/'builds'
    builds.mkdir()
    rows = []

    def build(name, packet=None):
        directory = builds/name
        directory.mkdir()
        command = [str(compiler), 'build', str(source), '--target', 'javascript', '-o', str(directory/'program.mjs')]
        if packet is not None:
            command += ['--data-images', str(packet)]
        start = time.monotonic_ns()
        result = subprocess.run(command, capture_output=True, timeout=timeout)
        elapsed = str(time.monotonic_ns() - start)
        if result.returncode:
            raise ValueError(result.stderr.decode(errors='replace')[:2000])
        measured = measure(directory, objective)
        manifest = json.loads((directory/'program.mjs.plan.json').read_text())
        if packet is not None and manifest['input_core_sha256'] != rows[0]['source_core_sha256']:
            raise ValueError('candidate changed checked source')
        return dict(name=name, packet=str(packet.relative_to(output)) if packet else None,
                    source_core_sha256=manifest['input_core_sha256'], build_ns=elapsed, **measured)

    # A failed or unmeasurable ordinary build cannot establish a baseline.
    rows.append(build('ordinary'))
    chosen = rows[0]
    rejected = []
    discovery_start = time.monotonic_ns()
    try:
        index = produce(compiler, source, library, output/'proposals', candidates=candidates, budget=budget)
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        index = dict(candidates=[])
        rejected.append(dict(candidate='discovery', reason=str(error)))
    discovery_ns = str(time.monotonic_ns() - discovery_start)
    for number, entry in enumerate(index['candidates']):
        packet = output/'proposals'/entry['packet']
        try:
            row = build('candidate-' + str(number), packet)
            rows.append(row)
            # Strict improvement only: ties and missing costs keep the baseline.
            if row['objective_bytes'] < chosen['objective_bytes']:
                chosen = row
        except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as error:
            rejected.append(dict(candidate=entry['packet'], reason=str(error)))
    if any(sha(Path(path).read_bytes()) != identity for path, identity in identities.items()):
        raise ValueError('artifact selection inputs changed')
    shutil.copytree(builds/chosen['name'], output/'bundle')
    if measure(output/'bundle', objective) != {k: chosen[k] for k in ('objective_bytes', 'raw_bytes', 'files', 'binding')}:
        raise ValueError('selected artifact copy changed')
    receipt = dict(schema=1, objective=objective, selected=chosen['name'], binding=chosen['binding'],
                   baseline_bytes=rows[0]['objective_bytes'], selected_bytes=chosen['objective_bytes'],
                   source_core_sha256=rows[0]['source_core_sha256'], inputs=identities,
                   discovery_ns=discovery_ns, candidates=rows, rejected=rejected,
                   scope='Explicit full-artifact size objective; sum of individually encoded files, including all metadata/providers. Selection receipt and replay sources are outside the shipped bundle. Build times are single observations; startup, runtime and memory are unpriced. No latency selection or default. Compiler finite-value checks do not prove emitted JavaScript.')
    (output/'selection.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('compiler', 'source', 'library', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--objective', choices=('raw', 'gzip-9'), default='gzip-9')
    parser.add_argument('--candidates', type=int, default=32)
    parser.add_argument('--budget', type=int, default=256)
    parser.add_argument('--timeout', type=int, default=120)
    args = parser.parse_args()
    print(json.dumps(select(args.compiler, args.source, args.library, args.output,
                            objective=args.objective, candidates=args.candidates,
                            budget=args.budget, timeout=args.timeout)))


if __name__ == '__main__':
    main()
