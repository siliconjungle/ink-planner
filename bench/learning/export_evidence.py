"""Export bounded reproducibility receipts, never private indexes or whole stores."""
import argparse
import gzip
import json
from pathlib import Path

ROOT_FILES = ('environment.json', 'manifest.json', 'base-snapshot.json', 'base-names.json',
              'model.json', 'retrieval.json', 'training-cost.json', 'training-results.json',
              'training-trajectories.json', 'baseline.json', 'baseline-calibration.json',
              'frozen.json', 'validation-rows.json', 'validation-report.json',
              'validation-aborted.json', 'final-rows.json', 'final-report.json')
TRIAL_FILES = ('request.json', 'result.json', 'worker.json', 'plan.json', 'best-checked-plan.json',
               'trace.json', 'attempts.jsonl', 'runtime.json', 'runtime-request.json',
               'stderr.log', 'planner.stdout')
LLM_FILES = ('source.core.json', 'subject.json', 'obligations.json', 'attempts.json',
             'usage.json', 'reply-0.json', 'reply-1.json', 'candidate.json', 'reply-schema.json')


def export(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    inventory = []
    paths = [source/name for name in ROOT_FILES]
    for trial in sorted((source/'trials').glob('*')):
        paths.extend(trial/name for name in TRIAL_FILES)
        paths.extend(trial/'llm'/name for name in LLM_FILES)
    for path in paths:
        if not path.is_file():
            continue
        if path.stat().st_size > 128_000_000:
            raise ValueError('receipt exceeds export limit: '+str(path))
        relative = path.relative_to(source)
        target = destination/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        raw = path.read_bytes()
        if len(raw) > 64_000:
            target = target.with_name(target.name+'.gz')
            target.write_bytes(gzip.compress(raw, mtime=0))
        else:
            target.write_bytes(raw)
        import hashlib
        inventory.append(dict(path=str(target.relative_to(destination)),
                              original_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest()))
    (destination/'inventory.json').write_text(json.dumps(dict(schema=1, files=inventory,
        excluded='Private indexes, temporary compiler files, generated programs and base object bodies; rebuild from pinned source.'), indent=2)+'\n')
    return len(inventory)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    print(export(args.source, args.destination))
