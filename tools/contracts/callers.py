#!/usr/bin/env python3
# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
r"""Which goals of unchanged callers opened after a library change? (#924)

    python3 -B tools/contracts/callers.py OLD/rattle/library/core NEW/rattle/library/core \
        --package /path/to/rattle-x86_64-linux --caller tests/sequences/slice_rows --out review

    python3 -B tools/contracts/callers.py OLD NEW --library prices --caller shop \
        --caller audit --package /path/to/rattle-x86_64-linux --out review --format markdown

    python3 -B tools/contracts/callers.py OLD NEW --library prices --list-callers --out plan

Use two trusted local trees and one checked Linux release kit. Without --library, name
one simple core-only rattle_library. Rebuild core's interface, bodies and contracts,
not core's proofs. No Bazel evaluation. With --library, name the crate being changed
and the folders of Rattle.json packages using it, directly or through local path
dependencies. Each package gets a fresh offline prove on both sides. Only that
library's inputs may differ. See report.json and the raw logs in --out.
Use --list-callers for a dependency plan without a kit, --discover to prove that set.
--restore N tries at most N one-clause reversions per failing caller, each in a new copy.
Exit 0: list produced or proved on both sides; 1: open goals on either side; 2: incomplete.
"""
import argparse
from collections import namedtuple
import hashlib
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / '.github/scripts'))
import contracts  # noqa: E402

# Use the same kit checks and diagnostic parser as `cargo rattle prove`.
loader = importlib.machinery.SourceFileLoader('cargo_rattle', str(ROOT / 'stack/cargo-rattle/cargo-rattle'))
cargo = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(cargo)


def snapshot(root, patterns, *, third_party=None):
    files = {}
    for pattern in patterns:
        for path in sorted(root.glob(pattern)):
            # core links vendored .rt and .antt files into its source tree. Freeze the
            # content, not the link, and never silently omit a dangling input.
            if path.is_symlink() and not (third_party and path.is_file()
                                          and path.resolve().is_relative_to(third_party.resolve())):
                raise ValueError(f'not a regular input: {path}')
            if path.is_file():
                files[path.relative_to(root).as_posix()] = path.read_bytes()
    return files


def digest(files):
    rows = [(name, hashlib.sha256(data).hexdigest()) for name, data in sorted(files.items())]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def findings(left, right, prefix='rattle/library/core/'):
    # Review leads, not a proof dependency graph. A ghost in a TryFrom impl can change
    # while the forwarding TryInto method and the text of its ensures stay unchanged.
    paths = sorted(p for p in left.keys() | right.keys() if left.get(p) != right.get(p))
    rows = []
    def side(files, old):
        entries = [(prefix + p, files[p].decode()) for p in paths if p in files]
        return contracts.snapshot(entries, rows, old)
    contracts.diff_snapshots(side(left, True), side(right, False), rows)
    return [row.as_json(i) for i, row in enumerate(rows, 1)]


def regions(text):
    """Use the review scanner's exact tokens, never the shortened text of a finding."""
    ranges, offsets = {}, []
    tokens = contracts.rt_tokens(text, offsets=offsets, clauses=True)
    contracts.parse_tokens(tokens, ranges=ranges)
    spans = {}
    for key, matches in ranges.items():
        if len(matches) != 1 or matches[0] is None:
            spans[key] = None
            continue
        (start, stop), = matches
        first = offsets[start][0]
        last = first if start == stop else offsets[stop - 1][1]
        spans[key] = (first, last, tokens[start][1])
    return spans


def clause_tokens(text):
    """Compare the actual terms, including bare ghost values without their `ghost name =` prefix."""
    return [token for token, _ in contracts.rt_tokens(text, clauses=True)]


def reversions(before, after, skipped):
    """One old postcondition or ghost value at a time. Never undo a whole line or function."""
    for path in sorted(before):
        if not path.endswith('.rt') or before[path] == after.get(path):
            continue
        if path not in after:
            skipped.append({'file': path, 'reason': 'file removed or moved; not matching across paths'})
            continue
        try:
            old, new = before[path].decode(), after[path].decode()
            left, right = regions(old), regions(new)
        except ValueError as exc:
            skipped.append({'file': path, 'reason': str(exc)})
            continue
        for key, previous in left.items():
            owner, kind, label = key
            if kind == 'end':
                continue
            end = (owner, 'end', '')
            current = right.get(key)
            insert = key not in right and kind == 'ensures'
            if insert:
                current = right.get(end)
            if not previous or not current or (kind == 'ensures' and not (left.get(end) and right.get(end))):
                skipped.append({'file': path, 'owner': owner, 'clause': kind, 'label': label,
                                'reason': 'missing or ambiguous source range'})
                continue
            a, b, line = previous
            i, j, at = current
            original = old[a:b]
            replaced = new[i:j]
            if original == replaced or clause_tokens(original) == clause_tokens(replaced):
                continue
            info = dict(file=path, owner=owner, clause=kind, label=label, before_line=line, after_line=at,
                        restored=original, replaced=replaced)
            yield info, new, i, j


def restore(report, limit, before, after, run):
    """A successful intervention is evidence of sufficiency for this run, never a unique cause."""
    if not limit or report['before']['status'] != 'proved' or report['after']['status'] not in ('open', 'refused'):
        return
    trials, skipped = [], []
    summary = report['restoration'] = dict(trials=trials, skipped=skipped, omitted=0)
    # A finding can describe one atom of a larger clause. Count findings of
    # other kinds, not a difference between the number of findings and trials.
    summary['outside_scope'] = [row['id'] for row in report.get('changed_contracts', [])
                                if row['clause'] != 'ensures' and row['rule'] != 'ghost-changed']
    for info, text, start, stop in reversions(before, after, skipped):
        if len(trials) >= limit:
            summary['omitted'] += 1
            continue
        trial = dict(info, status='incomplete')
        trials.append(trial)
        replacement = info['restored'] if start != stop else ' ' + info['restored'] + ' '
        library = after.copy()
        library[info['file']] = (text[:start] + replacement + text[stop:]).encode()
        trial['library_digest'] = digest(library)
        try:
            with tempfile.TemporaryDirectory(prefix='restore-') as tmp:
                result = run(library, Path(tmp).resolve(), f'restore-{len(trials)}')
        except (OSError, ValueError, SystemExit) as exc:
            trial['error'] = str(exc)
            continue
        trial['status'] = result['status']
        for key in ('error', 'steps', 'log', 'not_reached', 'crate', 'location'):
            if key in result:
                trial[key] = result[key]
        if result['status'] == 'proved':
            trial['recovered'] = [row['goal'] for row in report.get('observations', [])
                                  if row['before'] == 'proved' and row['after'] == 'open'
                                  and ('checked' not in result or row['goal'].rsplit('::', 1)[0] in result['checked'])]
        elif result.get('goals'):
            trial['open'] = sorted(result['goals'])


def refusal(text):
    blocks, rest = cargo._blocks_of(text)
    goals = {}
    for block in blocks:
        entry = cargo._parse_block(block)
        if entry['severity'] != 'error':
            continue
        match = cargo._GOALS_HEAD.fullmatch(entry['message'])
        if not match:
            return None
        name = match[1]
        parsed = cargo._parse_goals(entry['body'], name)
        if not parsed:
            return None
        for goal in parsed:
            key = name + '::' + goal['name']
            if key in goals:
                return None
            goals[key] = goal['text']
    if any(cargo._BLOCK_HEAD.match(line) for line in rest):
        return None
    return goals or None


def compare(before, after):
    if any(side['status'] not in ('proved', 'open') for side in (before, after)):
        return {'status': 'incomplete'}, 2
    old, new = before['goals'], after['goals']
    # Absence from a failed run is not proof, even when we got other goals back.
    rows = []
    for key in sorted(old.keys() | new.keys()):
        def state(side):
            if key in side['goals']:
                return 'open'
            if side['status'] != 'proved':
                return 'not reported'
            # A green package run alone doesn't say that a particular declaration was checked.
            if 'checked' in side and key.rsplit('::', 1)[0] not in side['checked']:
                return 'not reported'
            return 'proved'
        rows.append({'goal': key, 'before': state(before), 'after': state(after)})
    return {'status': 'compared', 'observations': rows}, int(bool(old or new))


def write_tree(root, files):
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def antt(folder):
    return [word for p in sorted(folder.rglob('*.antt'))
            for word in ('--antt', f'{p.relative_to(folder)}={p}')]


def check(kit, core, caller, name, logs, work, timeout):
    logs.mkdir()
    write_tree(work / 'library/core', core)
    write_tree(work / 'caller', caller)
    for p in kit.p('source').iterdir():
        if p.name != 'library':
            (work / p.name).symlink_to(p, target_is_directory=True)
    out = Path(cargo._PROVE_BIN)
    (work / out / 'bazel').mkdir(parents=True)
    for path in ('logic.hashes', 'prebuilt/checked_logic'):
        (work / out / 'bazel' / Path(path).name).symlink_to(kit.p(path))
    lib = out / 'library/core'
    (work / lib).mkdir(parents=True)
    recipe = {s['args'][0]: s for s in kit.recipe if s['label'] == '//library/core:core'}
    result = {'status': 'incomplete', 'core': digest(core), 'steps': []}

    def step(label, args, outputs):
        log = logs / (label + '.log')
        item = {'step': label, 'log': str(log)}
        result['steps'].append(item)
        with log.open('wb') as stream:
            try:
                cmd = subprocess.run([kit.compiler_path, *args], cwd=work, stdout=stream,
                                     stderr=subprocess.STDOUT, timeout=timeout)
            except subprocess.TimeoutExpired:
                result['status'] = 'timeout'
                return False
        item['exit'] = cmd.returncode
        if cmd.returncode == 0:
            missing = [str(p) for p in outputs if not (work / p).is_file()]
            if not missing:
                return True
            item['missing'] = missing
        elif cmd.returncode == 1:
            result['status'] = 'refused'
            if label == 'theorem':
                goals = refusal(log.read_text(encoding='utf-8', errors='replace'))
                if goals:
                    result.update(status='open', goals=goals)
        return False

    for kind in ('interface', 'bodies', 'contracts'):
        rule = recipe[kind]
        args = rule['args']
        if kind == 'contracts':
            # The set of spec and impl files belongs to the revision, not the release.
            args = [a for i, a in enumerate(args) if a != '--antt' and not (i and args[i-1] == '--antt')]
            specs = []
            for p in sorted(core):
                if p.endswith('.antt'):
                    rel = p.removeprefix('specs/') if p.startswith('specs/') else '../' + p
                    specs += ['--antt', f'{rel}=library/core/{p}']
            args[-1:-1] = specs
        if not step('core-' + kind, args, [p for p in rule['writes'] if not p.endswith('.cache')]):
            return result

    base = ['--crate-name', name, '--library-crates', 'core', '--threads', '1',
            *kit.logic_words(False, work), '--logic-hashes', out / 'bazel/logic.hashes',
            '--checked-logic', out / 'bazel/checked_logic', '--contracts', lib / 'core.contracts']
    inputs = [*base, '--interface', lib / 'core.rti', '--codegen-interface', lib / 'core.rtc', '--untracked']
    source = 'caller/src/lib.rt'
    if not step('contracts', ['contracts', *inputs, *antt(work / 'caller/specs'), '--output', 'caller.contracts', source], ['caller.contracts']):
        return result
    if not step('theorem', ['theorem', *inputs, '--contracts', 'caller.contracts', *antt(work / 'caller/proofs'),
                            '--then-typing', '--output', 'caller.theorem', source], ['caller.theorem']):
        return result
    if step('typing', ['typing', *base, '--output', 'caller.typing', 'caller.theorem'], ['caller.typing']):
        result.update(status='proved', goals={})
    return result


def review(args, report):
    if args.caller.is_absolute() or '..' in args.caller.parts or not re.fullmatch('[a-z][a-z0-9_]*', args.caller.name):
        raise ValueError('expected a relative path to a core test crate')
    roots = args.before, args.after
    callers = [snapshot(root / args.caller, ['**/*']) for root in roots]
    if callers[0] != callers[1]:
        report.update(status='caller changed', files=sorted(p for p in callers[0].keys() | callers[1].keys()
                                                           if callers[0].get(p) != callers[1].get(p)))
        return 2
    caller = callers[0]
    if 'src/lib.rt' not in caller or 'BUILD.bazel' not in caller or any(p.startswith('lemmas/') for p in caller):
        raise ValueError('expected a core-only library without a separate lemmas tree')
    build = re.sub(rb'#.*', b'', caller['BUILD.bazel']).decode()
    if not re.fullmatch(r'\s*load\(\s*"//bazel:rules.bzl"\s*,\s*"rattle_library"\s*\)\s*'
                        rf'rattle_library\(\s*name\s*=\s*"{args.caller.name}"\s*,?\s*\)\s*', build):
        raise ValueError('unsupported caller build settings; expected just rattle_library(name = "...")')
    inputs = ['src/**/*', 'specs/**/*.antt', 'proofs/Impls.antt', 'proofs/Impls/*.antt', 'BUILD.bazel']
    cores = [snapshot(root, inputs, third_party=root.parent / 'third_party') for root in roots]
    if cores[0].get('BUILD.bazel') != cores[1].get('BUILD.bazel'):
        raise ValueError('the core build changed; this tool holds the recipe fixed')
    kit = cargo.Kit.load(SimpleNamespace(exe=args.package.resolve() / 'rattle'), sealed=False)
    kit.check_replay()
    report.update(caller=str(args.caller), caller_digest=digest(caller), kit=kit.json_sha,
                  compiler=kit.data['compiler_sha256'], changed_contracts=findings(*cores))
    for side, core in zip(('before', 'after'), cores):
        with tempfile.TemporaryDirectory(prefix='callers-') as work:
            report[side] = check(kit, core, caller, args.caller.name, args.out / side, Path(work), args.timeout)
    comparison, code = compare(report['before'], report['after'])
    report.update(comparison)

    def rerun(library, work, name):
        return check(kit, library, caller, args.caller.name, args.out / name, work, args.timeout)

    restore(report, getattr(args, 'restore', 0), *cores, rerun)
    if not kit.still_whole():
        report.pop('restoration', None)
        report.pop('observations', None)
        report['status'] = 'incomplete'
        raise ValueError('the proof kit or compiler changed during the comparison')
    return code


Inputs = namedtuple('Inputs', 'fixed library routes order library_path revision')


def load_graph(root, caller, work, *, planning=False):
    """Only pass private copies to cargo-rattle. Planning needs manifests and crate roots, not proofs."""
    root = root.resolve(strict=True)
    files = {}

    def inside(path):
        plain = Path(os.path.abspath(path))
        if not plain.is_relative_to(root) or path.resolve(strict=True) != plain:
            raise ValueError(f'expected a local path without links inside {root}: {path}')
        return plain

    def take_sources(base):
        # A glob of just the files loses empty folders called e.g. Missing.antt.
        # Reject what prove would refuse or report as left out before making the copy.
        try:
            mode = base.lstat().st_mode
        except FileNotFoundError:
            return
        if not stat.S_ISDIR(mode):
            raise ValueError(f'expected a plain folder: {base}')
        pending = [base]
        while pending:
            for path in pending.pop().iterdir():
                mode = path.lstat().st_mode
                if stat.S_ISDIR(mode):
                    if base.name != 'src' and cargo.stray_hint(path.name, is_folder=True):
                        raise ValueError(f'prove would leave out the folder {path}')
                    pending.append(path)
                elif stat.S_ISREG(mode):
                    files[path.relative_to(root).as_posix()] = path.read_bytes()
                else:
                    raise ValueError(f'not a regular input: {path}')

    def take(folder):
        file = inside(folder / cargo.MANIFEST)
        if not file.is_file():
            raise ValueError(f'not a regular input: {file}')
        data = files[file.relative_to(root).as_posix()] = file.read_bytes()
        manifest = cargo._manifest_json(data.decode())
        if not isinstance(manifest, dict) or not isinstance(manifest.get('crates'), dict):
            raise ValueError(f'expected a package with crates in {file}')
        for name, entry in manifest['crates'].items():
            if not isinstance(entry, dict):
                raise ValueError(f'invalid crate {name} in {file}')
            crate = inside(cargo._crate_path(folder, entry.get('path', '.'), name))
            if planning:
                # Let cargo decide whether this is a bin, a lib, or both.
                for stem in ('main', 'lib'):
                    for ext in ('rt', 'rs'):
                        entrypoint = crate / 'src' / f'{stem}.{ext}'
                        if entrypoint.is_file():
                            files[inside(entrypoint).relative_to(root).as_posix()] = entrypoint.read_bytes()
            else:
                for part in cargo._input_folders(False):
                    take_sources(crate / part)
        return manifest

    folder = inside(root / caller)
    packages = take(folder).get('packages', {})
    if not isinstance(packages, dict):
        raise ValueError(f'invalid packages in {caller}')
    # The root manifest lists even transitive packages. Never fetch or unpack a dependency.
    for dep, entry in packages.items():
        path = entry.get('path') if isinstance(entry, dict) else None
        if not isinstance(path, str) or Path(path).is_absolute():
            raise ValueError(f'{dep}: expected a relative path dependency')
        take(inside(folder / path))
    write_tree(work, files)
    args = SimpleNamespace(manifest_path=work / caller / cargo.MANIFEST, offline=True)
    project = cargo.load_project(args)
    wanted = cargo.pick_targets(project, args, 'prove')
    return project, wanted, cargo.crate_order(project, wanted), files


def caller_routes(project, wanted, order, library):
    if library not in order or project.crates[library].kind != 'lib':
        return {}

    # One shortest route per affected crate. A route is evidence of a dependency, not of
    # which clause a proof used. Only cargo-rattle decides what is in the build.
    routes = {library: [library]}
    for name in order:
        if name != library:
            below = [routes[d] for d in project.crates[name].deps if d in routes]
            if below:
                routes[name] = [name, *min(below, key=len)]
    del routes[library]
    return routes if any(name in routes for name in wanted) else {}


def freeze(root, caller, library, work):
    project, wanted, order, files = load_graph(root, caller, work)
    routes = caller_routes(project, wanted, order, library)
    if not routes:
        raise ValueError(f'{caller} does not use library {library}')

    # A library and its package's binary may share src/. Shared files cannot be
    # changed on the library side without changing the caller too.
    def inputs(crate):
        return {p.relative_to(work).as_posix() for p in
                cargo._proof_input_files(crate.name, crate.folder, bool(crate.program_of)).values()}

    crate = project.crates[library]
    allowed = inputs(crate)
    # Identify the library before removing shared files: its own program
    # shares src/ but an external caller of the same revision need not.
    manifest = (crate.package.folder / cargo.MANIFEST).relative_to(work).as_posix()
    revision = digest({p: files[p] for p in allowed | {manifest}})
    for name in order:
        if name != library:
            allowed.difference_update(inputs(project.crates[name]))
    variable = {p: files.pop(p) for p in allowed}
    return Inputs(files, variable, routes, order, crate.folder.relative_to(work).as_posix(), revision)


def proof_result(lines, exit_code, routes, order):
    """Require a complete prove stream, including a consistent final verdict and process status."""
    goals, places = {}, {}
    finish, error = None, None
    errors = 0
    for line in lines:
        try:
            row = cargo.loads_strict(line.rstrip('\r\n'))
        except cargo.Refusal as exc:
            raise ValueError(str(exc)) from exc
        if (not isinstance(row, dict) or type(row.get('version')) is not int or
                row['version'] != cargo.PROVE_JSON_VERSION or finish is not None):
            raise ValueError('unknown proof format or output after prove-finished')
        reason = row.get('reason')
        if not isinstance(reason, str) or not reason:
            raise ValueError('missing proof record reason')
        if reason == 'prove-finished':
            finish = row
        elif reason == 'goal':
            parts = [row.get(k) for k in ('crate', 'declaration', 'name', 'message')]
            if not all(isinstance(p, str) and p for p in parts) or row.get('status') not in ('open', 'refused', 'timed_out'):
                raise ValueError('incomplete goal')
            key = '::'.join(parts[:3])
            if key in goals:
                raise ValueError(f'ambiguous goal: {key}')
            goals[key] = row['message']
            if row['crate'] not in order:
                raise ValueError('goal outside the proof graph: ' + key)
            places[key] = {k: row.get(k) for k in ('file', 'line', 'column', 'status')}
        elif reason == 'error' and row.get('severity') != 'warning':
            errors += 1
            if error is None:
                error = row
        elif reason == 'left-out':
            return {'status': 'incomplete', 'error': 'prove left files out'}
    expected = dict(exit_status=exit_code, goals=len(goals), errors=errors)
    if not finish or finish.get('target') != cargo.PROOF_TARGET or any(
            type(finish.get(k)) is not int or finish[k] != v for k, v in expected.items()):
        raise ValueError('missing or inconsistent prove-finished')
    verdict = finish.get('verdict')
    result = {'status': 'incomplete', 'goals': goals, 'places': places}
    for key in ('errors_found', 'errors_listed', 'left_out', 'taken', 'assumed', 'assumed_may_lack', 'axioms'):
        if finish.get(key):
            result['error'] = f'{key}: {finish[key]}'
            return result
    if error:
        # An answer in proofs/ can fail to elaborate without opening any goal.
        # Keep the first diagnostic, but never turn it into a caller verdict.
        name = error.get('crate')
        result.update(status='refused', crate=name, error=error.get('message'),
                      location={k: error.get(k) for k in ('file', 'line', 'column')})
        if verdict == 'refused' and exit_code == cargo.FAILED and not goals and errors == 1 and name in order:
            result['not_reached'] = order[order.index(name) + 1:]
    elif verdict == 'proved' and exit_code == 0 and not goals:
        checked = finish.get('checked', [])
        if not isinstance(checked, list) or any(
                not isinstance(c, dict) or c.get('crate') not in order or
                not isinstance(c.get('declaration'), str) or not c['declaration'].strip()
                for c in checked):
            raise ValueError('invalid checked list')
        result.update(status='proved', checked=[f"{c['crate']}::{c['declaration']}" for c in checked])
    elif verdict == 'timed_out' or any(p['status'] == 'timed_out' for p in places.values()):
        result['status'] = 'timeout'
    elif verdict == 'refused' and exit_code == cargo.FAILED and goals:
        failed = {key.split('::', 1)[0] for key in goals}
        result['status'] = 'open' if failed.issubset(routes) else 'blocked'
        # prove stops at the first crate whose theorem fails. The packages above
        # it have no verdict; don't let the absence of their goals look like a fix.
        if len(failed) == 1 and (name := next(iter(failed))) in order:
            result['not_reached'] = order[order.index(name) + 1:]
    else:
        result['error'] = finish.get('message') or f'no verdict ({verdict})'
    return result


def locate(result, work, caller):
    """Report files in the input tree, never paths into a vanished private copy."""
    def relative(place):
        file = place.get('file')
        if isinstance(file, str) and file:
            path = (work / caller / file).resolve()
            return path.relative_to(work).as_posix() if path.is_relative_to(work) else None

    for place in result.get('places', {}).values():
        place['file'] = relative(place)
    if 'location' in result:
        result['location']['file'] = relative(result['location'])


def prove_package(args, caller, work, log, inputs):
    command = [sys.executable, '-B', cargo.__file__, 'prove', '--compiler', str(args.package.resolve()),
               '--offline', '--no-cache', '--no-values', '--no-unfold', '--message-format', 'json', '-j', '1']
    with log.with_suffix('.jsonl').open('wb') as out, log.with_suffix('.log').open('wb') as err:
        with subprocess.Popen(command, cwd=work / caller, stdout=out, stderr=err, start_new_session=True,
                              env={**os.environ, 'CARGO_RATTLE_HOME': str(work.parent / 'home')}) as process:
            try:
                code = process.wait(timeout=args.timeout)
            except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
                os.killpg(process.pid, signal.SIGKILL)
                if isinstance(exc, KeyboardInterrupt):
                    raise
                return {'status': 'timeout'}
    with log.with_suffix('.jsonl').open(encoding='utf-8') as stream:
        result = proof_result(stream, code, inputs.routes, inputs.order)
    locate(result, work, caller)
    return result


def review_project(args, caller, logs, result, *, batch=None):
    if caller.is_absolute() or '..' in caller.parts:
        raise ValueError('expected a relative path to a caller package')
    with tempfile.TemporaryDirectory(prefix='callers-') as tmp:
        base = Path(tmp).resolve()
        work = [base / side / 'tree' for side in ('before', 'after')]
        old, new = [freeze(root, caller, args.library, folder)
                    for root, folder in zip((args.before, args.after), work)]
        if old.library_path != new.library_path:
            raise ValueError(f'{args.library} refers to different libraries: {old.library_path}, {new.library_path}')
        if old.fixed != new.fixed or old.routes != new.routes or old.order != new.order:
            result.update(status='caller changed', files=sorted(
                p for p in old.fixed.keys() | new.fixed.keys() if old.fixed.get(p) != new.fixed.get(p)))
            return 2
        # Explicit callers need the same identity check as discovery. Also pin
        # the bytes: we copy each caller separately, not at the same instant.
        if batch is not None:
            revisions = {'before': old.revision, 'after': new.revision}
            if batch.setdefault('library_path', old.library_path) != old.library_path:
                raise ValueError(f'{args.library} refers to different libraries: '
                                 f"{batch['library_path']}, {old.library_path}")
            if batch.setdefault('library_digests', revisions) != revisions:
                raise ValueError(f'{args.library} changed between callers')
        result.update(caller_digest=digest(old.fixed), routes=old.routes, order=old.order,
                      changed_contracts=findings(old.library, new.library, ''),
                      changed_files=sorted(p for p in old.library.keys() | new.library.keys()
                                           if old.library.get(p) != new.library.get(p)))
        logs.mkdir()
        for side, tree, inputs in zip(('before', 'after'), work, (old, new)):
            result[side] = prove_package(args, caller, tree, logs / side, inputs)
            result[side].update(library_digest=digest(inputs.library), log=f'{logs.name}/{side}.log')
        comparison, code = compare(result['before'], result['after'])
        result.update(comparison)

        def rerun(library, folder, name):
            tree = folder / 'tree'
            write_tree(tree, new.fixed)
            write_tree(tree, library)
            run = prove_package(args, caller, tree, logs / name, new)
            run['log'] = f'{logs.name}/{name}.log'
            return run

        restore(result, getattr(args, 'restore', 0), old.library, new.library, rerun)
        return code


def package_roots(root):
    """All physical packages below root, including those nested in another package."""
    pending = [root]
    while pending:
        folder = pending.pop()
        for path in folder.iterdir():
            if path.name == '.git':
                continue
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise ValueError(f'cannot discover through a link: {path}')
            if path.name == cargo.MANIFEST:
                yield folder.relative_to(root)
            elif stat.S_ISDIR(mode):
                pending.append(path)


def discover(args, report):
    """Union, not intersection: a deleted caller or a lost edge must stay visible."""
    report.update(library=args.library, scope='local crate graphs only; no proofs run')
    selected = {}
    library_paths = set()
    for side, root in (('before', args.before), ('after', args.after)):
        root = root.resolve(strict=True)
        for caller in sorted(package_roots(root)):
            with tempfile.TemporaryDirectory(prefix='caller-graph-') as tmp:
                work = Path(tmp).resolve()
                try:
                    project, wanted, order, _ = load_graph(root, caller, work, planning=True)
                except (OSError, ValueError, SystemExit) as exc:
                    raise ValueError(f'{side} {caller}: cannot determine dependencies: {exc}') from exc
                routes = caller_routes(project, wanted, order, args.library)
                if routes:
                    library_paths.add(project.crates[args.library].folder.relative_to(work))
                    selected.setdefault(caller, {})[side] = [routes[n] for n in wanted if n in routes]
    if not selected:
        raise ValueError(f'no local caller of library {args.library} in either tree')
    if len(library_paths) != 1:
        raise ValueError(f'{args.library} refers to different libraries: ' + ', '.join(map(str, sorted(library_paths))))
    report['library_path'] = library_paths.pop().as_posix()
    callers = sorted(selected)
    report['selection'] = [{'caller': path.as_posix(), **selected[path]} for path in callers]
    return callers


def review_packages(args, report):
    kit = cargo.Kit.load(SimpleNamespace(exe=args.package.resolve() / 'rattle'), sealed=False)
    report.update(library=args.library, projects=[], kit=kit.json_sha, compiler=kit.data['compiler_sha256'],
                  target=cargo.PROOF_TARGET, scope='fresh cargo rattle prove of each named package; no tests executed')
    code = 0
    for i, caller in enumerate(args.caller, 1):
        result = {'caller': caller.as_posix(), 'status': 'incomplete'}
        report['projects'].append(result)
        try:
            code = max(code, review_project(args, caller, args.out / str(i), result, batch=report))
        except (OSError, ValueError, SystemExit) as exc:
            result['error'] = str(exc)
            code = 2
    if not kit.still_whole():
        report['projects'].clear()
        raise ValueError('the proof kit or compiler changed during the comparison')
    report['status'] = 'incomplete' if code == 2 else 'compared'
    return code


def markdown(report):
    """Indented code, not active Markdown from source text, paths or diagnostics."""
    lines = ['### Caller proofs: ' + report['status'], '', report['scope'], '']

    def show(text):
        lines.extend('    ' + row for row in text.splitlines())

    if report.get('error'):
        show(report['error'])
    for pick in report.get('selection', []):
        show(pick['caller'])
        for side in ('before', 'after'):
            routes = [' → '.join(route) for route in pick.get(side, [])]
            show(f"  {side}: " + ('; '.join(routes) or 'not a caller'))
    for project in report.get('projects', [] if 'selection' in report else [report]):
        show(f"{project.get('caller', 'caller')}: {project['status']}")
        for change in project.get('changed_contracts', []):
            show(f"  {change['side']} {change['file']}:{change['line']}  {change['subject']}  {change['what']}")
            if change.get('before') or change.get('after'):
                show(f"    {change['before'] or '∅'} → {change['after'] or '∅'}")
        for row in project.get('observations', []):
            key = row['goal']
            side = project['after'] if row['after'] == 'open' else project['before']
            route = project.get('routes', {}).get(key.split('::', 1)[0])
            show(f"  {key}  {row['before']} → {row['after']}  {side['goals'][key]}")
            place = side.get('places', {}).get(key)
            if place and place['file']:
                show(f"    {place['file']}:{place['line']}")
            if route:
                show('    dependency: ' + ' → '.join(route))
        for side in ('before', 'after'):
            if side in project:
                run = project[side]
                show(f"  {side}: {run['status']}  {run.get('error', run.get('log', ''))}".rstrip())
                if run['status'] == 'refused' and run.get('crate'):
                    show('    stopped at: ' + run['crate'])
                    place = run.get('location', {})
                    if place.get('file'):
                        show('    ' + ':'.join(str(place[k]) for k in ('file', 'line', 'column') if place.get(k)))
                    route = project.get('routes', {}).get(run['crate'])
                    if route:
                        show('    dependency: ' + ' → '.join(route))
                if run.get('not_reached'):
                    show('    not reached: ' + ', '.join(run['not_reached']))
                if run['status'] == 'blocked':
                    for goal in run['goals']:
                        show('    stopped at: ' + goal)
        if 'restoration' in project:
            summary = project['restoration']
            show('  One change put back at a time (not a unique cause):')
            for trial in summary['trials']:
                show(f"    {trial['file']}:{trial['before_line']} {trial['owner']}  {trial['status']}")
                show(f"      {trial['replaced'] or '∅'} → {trial['restored']}")
                for goal in trial.get('recovered', []):
                    show(f"      proved again: {goal}")
                for goal in trial.get('open', []):
                    show(f"      still open: {goal}")
                if trial.get('error'):
                    show(f"      {trial['error']}")
            show(f"    skipped: {len(summary['skipped'])}, over budget: {summary['omitted']}")
            if summary.get('outside_scope'):
                show(f"    outside restoration scope: {len(summary['outside_scope'])} findings"
                     " (only plain ensures and changed ghost values are tried)")
        if project is not report and project.get('error'):
            show(project['error'])
        for path in project.get('files', []):
            show('  changed: ' + path)
        lines.append('')
    return '\n'.join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ['before', 'after']:
        p.add_argument(name, type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--package', type=Path, help='Linux kit; required unless listing callers')
    select = p.add_mutually_exclusive_group(required=True)
    select.add_argument('--caller', type=Path, action='append', help='relative path; repeat for packages')
    select.add_argument('--discover', action='store_true', help='prove the callers found in either local tree')
    select.add_argument('--list-callers', action='store_true', help='list dependency routes without running proofs')
    p.add_argument('--library', help='compare local Rattle.json projects, changing only this library crate')
    p.add_argument('--format', choices=['json', 'markdown'], default='json')
    p.add_argument('--restore', type=int, metavar='N', help='try up to N single restorations per failing caller')
    p.add_argument('--timeout', type=int, default=300, help='seconds per package run, or per compiler step for core')
    args = p.parse_args()
    if args.restore is not None and (args.restore < 1 or args.list_callers):
        p.error('--restore needs a positive budget and a proof run')
    if not args.package and not args.list_callers:
        p.error('proving callers needs --package')
    if not args.caller and not args.library:
        p.error('finding callers needs --library')
    if args.caller and len(set(args.caller)) != len(args.caller):
        p.error('name each caller only once')
    if not args.library and len(args.caller) != 1:
        p.error('more than one --caller needs --library')
    if args.timeout <= 0 or args.out.exists():
        p.error('use a positive timeout and a new output directory')
    args.out.mkdir(parents=True)
    report = {'status': 'incomplete', 'scope': 'caller theorem and typing only; core contracts assumed'}
    try:
        if args.library:
            if args.discover or args.list_callers:
                args.caller = discover(args, report)
            if args.list_callers:
                report['status'] = 'listed'
                code = 0
            else:
                code = review_packages(args, report)
        else:
            args.caller, = args.caller
            code = review(args, report)
    except (OSError, ValueError, SystemExit) as exc:
        report['error'] = str(exc)
        code = 2
    data = json.dumps(report, indent=2, ensure_ascii=False)
    (args.out / 'report.json').write_text(data + '\n', encoding='utf-8')
    print(markdown(report) if args.format == 'markdown' else data)
    return code


if __name__ == '__main__':
    sys.exit(main())
