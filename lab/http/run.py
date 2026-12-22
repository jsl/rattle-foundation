#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a trusted local HTTP revision and optionally time it against a base."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import random
from statistics import median
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def output(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def prepare(rev, out, count):
    commit = output('git', 'rev-parse', '--verify', '--end-of-options', rev + '^{commit}')
    out.mkdir()
    archive = subprocess.check_output(
        ['git', 'archive', commit, 'stack/http/src'], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        if any(not (m.isdir() or m.isfile()) for m in tar):
            raise ValueError('unexpected source entry')
        tar.extractall(out, filter='data')
    lib = out / 'libhttp.rlib'
    rust = ['rustc', '--edition=2021', '-O', '-Ccodegen-units=1']
    subprocess.run([*rust, '--crate-type=rlib', '--crate-name=http',
                    out / 'stack/http/src/lib.rs', '-o', lib], check=True)
    for name in ['check', 'bench']:
        subprocess.run([*rust, HERE / (name + '.rs'), '--extern', f'http={lib}',
                        '-o', out / name], check=True)
    checks = output(out / 'check', str(count))
    return dict(commit=commit, checks=checks,
                bench_sha256=hashlib.sha256((out / 'bench').read_bytes()).hexdigest())


def measure(exe):
    rows = [line.split() for line in output(exe).splitlines()]
    if not rows or len({k for k, _ in rows}) != len(rows):
        raise ValueError('missing or duplicate timings')
    return {k: float(v) for k, v in rows}


def compare(work, repetitions):
    order = ['base', 'candidate']
    rng = random.Random(23)
    samples = []
    for i in range(repetitions):
        if i % 2 == 0:
            rng.shuffle(order)
        else:
            order.reverse()
        pair = {k: measure(work / k / 'bench') for k in order}
        if pair['base'].keys() != pair['candidate'].keys():
            raise ValueError('inconsistent workloads')
        samples.append(pair)
    summary = {}
    for name in samples[0]['base']:
        a = [pair['base'][name] for pair in samples]
        b = [pair['candidate'][name] for pair in samples]
        summary[name] = dict(base_ns=median(a), candidate_ns=median(b),
                             ratio=median(y / x for x, y in zip(a, b)))
    return dict(samples=samples, summary=summary)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('candidate', nargs='?', default='HEAD')
    ap.add_argument('--base')
    ap.add_argument('--full', action='store_true')
    ap.add_argument('--pairs', type=int, default=12)
    args = ap.parse_args()
    if args.pairs < 2 or args.pairs % 2:
        ap.error('use a positive even pair count of at least two')
    count = 300000 if args.full else 1000
    report = dict(schema=1, rustc=output('rustc', '-Vv'), arch=platform.machine(),
                  os=platform.system(), seed='0x7a15ff031', samples_per_seed=count,
                  harness=output('git', 'rev-parse', 'HEAD'),
                  affinity=sorted(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else None)
    with tempfile.TemporaryDirectory(prefix='http-lab-') as tmp:
        work = Path(tmp)
        report['candidate'] = prepare(args.candidate, work / 'candidate', count)
        if args.base:
            report['base'] = prepare(args.base, work / 'base', count)
            report.update(compare(work, args.pairs))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
