"""Bounded candidate packets for unchanged source; no performance selection.

The compiler exports typed literal sites and independently checks every complete
generator value when building a packet. Payload length orders proposals only.
"""
import argparse
import json
from pathlib import Path
import subprocess

from .procedural_data import propose


def produce(compiler, source, library, output, *, candidates=32, budget=256):
    from producers.procedural_data import constructor
    if (type(candidates) is not int or not 1 <= candidates <= 32
            or type(budget) is not int or not 1 <= budget <= 4096):
        raise ValueError('data image candidate budget')
    source, library, output = (Path(p).resolve() for p in (source, library, output))
    result = subprocess.run([str(compiler), 'emit-data-image-sites', str(source)],
                            capture_output=True, timeout=60)
    if result.returncode:
        raise ValueError(result.stderr.decode()[:2000])
    if len(result.stdout) > 16_000_000:
        raise ValueError('data image discovery transport budget')
    discovered = json.loads(result.stdout)
    if discovered.get('schema') != 1 or not isinstance(discovered.get('sites'), list) or len(discovered['sites']) > 64:
        raise ValueError('data image discovery schema')
    output.mkdir(parents=True, exist_ok=False)
    proposals, combined = [], []
    for site_index, site in enumerate(discovered['sites']):
        if len(proposals) >= candidates:
            break
        recipes, receipt = propose(site['words'], budget=budget)
        reusable = [r for r in recipes if r[0] != 0 and len(r) < len(site['words']) + 2]
        for recipe_index, recipe in enumerate(reusable):
            if len(proposals) >= candidates:
                break
            name = f'generator-{site_index}-{recipe_index}.ink'
            (output / name).write_text(constructor(recipe, len(site['words']), library))
            image = dict(function=site['function'], path=site['path'], generator_source=name, entry='make')
            if recipe_index == 0:
                combined.append(image)
            proposals.append(dict(images=[image], discovery=receipt))
    if len(combined) > 1:
        proposals = proposals[:candidates - 1] + [dict(images=combined)]
    entries = []
    for index, proposal in enumerate(proposals):
        name = f'images-{index}.json'
        packet = dict(schema=1, checking_fuel=10_000_000, images=proposal['images'])
        (output / name).write_text(json.dumps(packet, indent=2) + '\n')
        entries.append(dict(packet=name, images=len(proposal['images'])))
    index = dict(schema=1, source=str(source), source_core_sha256=discovered['source'],
                 candidates=entries, baseline='ordinary unchanged module',
                 scope='Untrusted finite-data proposals; complete compiler replay and compatible full-artifact/lifecycle evidence remain required')
    (output / 'candidates.json').write_text(json.dumps(index, indent=2) + '\n')
    return index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('compiler', 'source', 'library', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--candidates', type=int, default=32)
    parser.add_argument('--budget', type=int, default=256)
    args = parser.parse_args()
    print(json.dumps(produce(args.compiler.resolve(), args.source, args.library, args.output,
                             candidates=args.candidates, budget=args.budget)))


if __name__ == '__main__':
    main()
