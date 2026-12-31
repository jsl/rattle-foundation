# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""python3 -B -m unittest discover -s tools/contracts -p test_callers.py"""
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

import callers


OPEN = '''error: `replace_array` has goals that its tactic doesn't prove
  --> caller/src/lib.rt:27:1
   |
27 | pub fn replace_array()
   | ^
    goal returns-clause-left, line 32 : items.new ≡ replacement

found 1 error
'''


class Restoring(unittest.TestCase):
    def test_ranges_are_distinct_even_on_one_line_and_ignore_comments(self):
        before = '''// ensures { not this one }
impl A { fn price() ensures one { val ≡ 4 } ensures two { nested { x } } { 4 } }
impl B { fn price() ensures one { val ≡ 7 } { 7 } }'''
        after = before.replace('val ≡ 4', 'val ≤ 5').replace('nested { x }', 'nested { y }').replace('{ 4 }', '{ 5 }')
        trials = list(callers.reversions({'m.rt': before.encode()}, {'m.rt': after.encode()}, []))
        self.assertEqual([trial['restored'] for trial, *_ in trials],
                         ['ensures one { val ≡ 4 }', 'ensures two { nested { x } }'])
        first, text, i, j = trials[0]
        self.assertEqual(text[:i] + first['restored'] + text[j:], after.replace('val ≤ 5', 'val ≡ 4'))

    def test_ghost_value_and_deleted_clause_leave_the_new_body_alone(self):
        old = 'impl C { ghost post = { λ n. n ≡ 4 }; fn f() ensures equal { result ≡ 4 } { 4 } }'
        new = 'impl C { ghost post = { λ n. n ≤ 5 }; fn f() { 5 } }'
        (ghost, text, i, j), (deleted, _, start, end) = callers.reversions(
            {'src/lib.rt': old.encode()}, {'src/lib.rt': new.encode()}, [])
        self.assertEqual(text[:i] + ghost['restored'] + text[j:], new.replace('n ≤ 5', 'n ≡ 4'))
        self.assertEqual((deleted['restored'], start, end), ('ensures equal { result ≡ 4 }', new.index('{ 5 }'),
                                                             new.index('{ 5 }')))

    def test_array_ghost_follows_its_impl_and_not_its_position(self):
        first = "impl<'a, T, const N: usize> From<&'a [T]> for [T; N] { ghost gives = { read }; }"
        second = "impl<'a, T, const N: usize> From<&'a mut [T]> for &'a mut [T; N] { ghost gives = { lend }; }"
        old = (first + second).encode()
        new = (second + first).replace('lend', 'less').encode()
        (trial, text, i, j), = callers.reversions({'x.rt': old}, {'x.rt': new}, [])
        self.assertEqual(text[:i] + trial['restored'] + text[j:], second + first)
        self.assertIn('mut', trial['owner'])

    def test_a_cfg_sibling_can_be_unbraced(self):
        pair = '#[cfg(windows)] impl C { ghost x = %s; } #[cfg(unix)] impl C { ghost x = %s; }'
        old = (pair % ('{ a }', 'b')).encode()
        new = (pair % ('a', '{ c }')).encode()
        skipped = []
        self.assertEqual(list(callers.reversions({'x.rt': old}, {'x.rt': new}, skipped)), [])
        self.assertIn('ambiguous', skipped[0]['reason'])

    def test_a_move_is_reported_without_rewriting_a_same_named_function(self):
        old = {'src/a.rt': b'fn f() ensures { a } {}', 'src/c.rt': b'fn c() ensures { b } {}'}
        new = {'src/b.rt': b'fn f() {}', 'src/c.rt': b'fn c() ensures { d } {}'}
        skipped = []
        (trial, _, _, _), = callers.reversions(old, new, skipped)
        self.assertEqual((trial['file'], trial['owner']), ('src/c.rt', 'c'))
        self.assertEqual([row['file'] for row in skipped], ['src/a.rt'])
        self.assertIn('moved', skipped[0]['reason'])

    def test_skip_a_scanner_limit_and_spend_the_budget_on_the_real_change(self):
        nested = b'macro_rules! m {' * 12 + b'}' * 12
        old = {'a.rt': nested, 'b.rt': b'fn f() ensures { a } {} fn g() ensures { b } {}'}
        new = {'a.rt': nested + b' ', 'b.rt': b'fn f() ensures /* note */ { {- detail -} a\n } {} fn g() ensures { c } {}'}
        report = {'before': {'status': 'proved'}, 'after': {'status': 'open'}}
        callers.restore(report, 1, old, new, lambda *_: {'status': 'open'})
        summary = report['restoration']
        self.assertEqual(summary['skipped'][0]['file'], 'a.rt')
        self.assertIn('deeply', summary['skipped'][0]['reason'])
        self.assertEqual([row['owner'] for row in summary['trials']], ['g'])
        self.assertEqual(summary['omitted'], 0)
        self.assertEqual(report['after']['status'], 'open')

    def test_antt_comments_do_not_spend_a_trial_or_change_what_is_checked(self):
        old = "fn f() ensures { ⊤ } {}\nfn g() -> u8 ensures { result ≡ 2 } { 2 }"
        for comment in ("-- note", "{- outer {- inner -} note -}"):
            with self.subTest(comment=comment):
                new = old.replace("{ ⊤ }", "{\n    " + comment + "\n    ⊤\n}").replace("≡ 2", "≤ 2")
                report = {'before': {'status': 'proved'}, 'after': {'status': 'open'}}
                seen = []

                def trial(tree, work, name):
                    seen.append(tree['price.rt'].decode())
                    return {'status': 'open'}

                callers.restore(report, 1, {'price.rt': old.encode()}, {'price.rt': new.encode()}, trial)
                self.assertEqual(seen, [new.replace("≤ 2", "≡ 2")])
                self.assertEqual(report['restoration']['omitted'], 0)

    def test_antt_delimiters_in_rattle_comments_cannot_hide_a_weaker_clause(self):
        for comment in ('/* {- */', '/* -- */', '// {-\n', '/* outer /* {- */ inner */'):
            with self.subTest(comment=comment):
                old = 'fn f() -> u8 ensures ' + comment + ' exact { result ≡ 2 } { 2 }'
                new = old.replace('≡ 2', '≤ 2')
                (trial, text, i, j), = callers.reversions({'m.rt': old.encode()}, {'m.rt': new.encode()}, [])
                self.assertEqual((trial['label'], text[:i] + trial['restored'] + text[j:]), ('exact', old))

    def test_comment_gaps_separate_words_but_do_not_start_or_extend_line_comments(self):
        old = b'ghost post = { f x };'
        for gap in (b'{- note -}', b' {- -- /* -}', b' -- /*\n'):
            with self.subTest(gap=gap):
                new = old.replace(b'f x', b'f' + gap + b'x')
                self.assertEqual(list(callers.reversions({'m.rt': old}, {'m.rt': new}, [])), [])
                (trial, _, _, _), = callers.reversions({'m.rt': old.replace(b'f x', b'fx')}, {'m.rt': new}, [])
                self.assertEqual(trial['restored'], '{ fx }')

    def test_rattle_delimiters_inside_antt_cannot_hide_a_changed_clause(self):
        for body in ('{- https://e.org -}\n result ≡ 2 {- } -}', '-- as in core/*\n result ≡ 2\n -- and */x'):
            with self.subTest(body=body):
                old = 'fn f() -> u8 ensures {\n ' + body + '\n } { 2 }'
                new = old.replace('≡ 2', '≤ 2')
                skipped = []
                (trial, text, i, j), = callers.reversions({'m.rt': old.encode()}, {'m.rt': new.encode()}, skipped)
                self.assertEqual(skipped, [])
                self.assertEqual(text[:i] + trial['restored'] + text[j:], old)
                plain = old.replace(body, 'result ≡ 2')
                self.assertEqual(list(callers.reversions({'m.rt': old.encode()}, {'m.rt': plain.encode()}, [])), [])

    def test_rattle_delimiters_in_a_ghost_value_are_not_comments(self):
        old = b'ghost post = { f x };'
        new = b'ghost post = { f/* -- */ {- note -}\nx };'
        (trial, text, i, j), = callers.reversions({'m.rt': old}, {'m.rt': new}, [])
        self.assertEqual(text[:i] + trial['restored'] + text[j:], old.decode())

    def test_comment_markers_in_a_ghost_string_still_change_the_trial(self):
        old = b'ghost word = { "-- one" };'
        new = b'ghost word = { "-- two" };'
        (trial, text, start, end), = callers.reversions({'x.rt': old}, {'x.rt': new}, [])
        self.assertEqual((text[:start] + trial['restored'] + text[end:]).encode(), old)

    def test_a_failed_trial_says_what_is_open_not_that_the_missing_goal_proved(self):
        before = {'x.rt': b'fn f() ensures { exact } {}'}
        after = {'x.rt': b'fn f() requires { positive } ensures { weaker } {}'}
        report = dict(status='compared', scope='caller', before={'status': 'proved'}, after={'status': 'open'},
                      changed_contracts=callers.findings(before, after))
        callers.restore(report, 1, before, after, lambda *_: {'status': 'open', 'goals': {'g::returns': 'value'}})
        text = callers.markdown(report)
        self.assertIn('still open: g::returns', text)
        self.assertNotIn('proved again:', text)
        self.assertIn('outside restoration scope: 1', text)
        (number,) = report['restoration']['outside_scope']
        self.assertEqual(report['changed_contracts'][number - 1]['clause'], 'requires')

    def test_a_trial_only_report_can_have_no_eligible_change(self):
        for mark in ('requires', 'ensures*', 'always', 'panics_only_if', 'total'):
            with self.subTest(mark=mark):
                new = 'fn f() {}'
                if mark == 'total':
                    old = '#[total] ' + new
                else:
                    old = 'fn f() ' + mark + ' { x } {}'
                a, b = {'x.rt': old.encode()}, {'x.rt': new.encode()}
                report = dict(status='incomplete', scope='caller', before={'status': 'proved'},
                              after={'status': 'refused'}, changed_contracts=callers.findings(a, b))
                callers.restore(report, 1, a, b, lambda *_: self.fail('no eligible clause'))
                self.assertTrue(report['restoration']['outside_scope'])
                self.assertIn('outside restoration scope:', callers.markdown(report))
                self.assertEqual(callers.compare(report['before'], report['after'])[1], 2)

    def test_repeated_labels_are_not_paired_by_order(self):
        old = b'fn f() ensures { a } ensures { b } {}'
        new = b'fn f() ensures { b } {}'
        skipped = []
        self.assertEqual(list(callers.reversions({'a.rt': old}, {'a.rt': new}, skipped)), [])
        self.assertEqual(skipped[0]['owner'], 'f')

    def test_a_trial_is_not_a_verdict_on_the_reviewed_version(self):
        first = {'status': 'proved', 'goals': {}, 'checked': ['shop::pay']}
        second = {'status': 'open', 'goals': {'shop::pay::returns': 'result ≡ p'}}
        report = dict(before=first, after=second, **callers.compare(first, second)[0])
        old = {'x.rt': b'fn f() ensures a { one } ensures b { two } ensures c { three } {}'}
        new = {'x.rt': b'fn f() ensures a { x } ensures b { y } ensures c { z } {}'}
        outcomes = iter([dict(first, checked=['shop::other']), {'status': 'timeout'}])
        callers.restore(report, 2, old, new, lambda *_: next(outcomes))
        summary = report['restoration']
        self.assertEqual(summary['omitted'], 1)
        self.assertEqual(summary['trials'][0]['recovered'], [])
        self.assertEqual(summary['trials'][1]['status'], 'timeout')
        self.assertEqual(report['observations'][0]['after'], 'open')


class Compare(unittest.TestCase):
    def test_report_the_actual_postcondition_not_a_position(self):
        goals = callers.refusal(OPEN.replace('line 32', 'line 42'))
        self.assertEqual(goals, {'replace_array::returns-clause-left': 'items.new ≡ replacement'})
        good, bad = {'status': 'proved', 'goals': {}}, {'status': 'open', 'goals': goals}
        for old, new in [(good, bad), (bad, good)]:
            report, code = callers.compare(old, new)
            self.assertEqual(code, 1)
            self.assertEqual(report['observations'], [{'goal': 'replace_array::returns-clause-left',
                                                       'before': old['status'], 'after': new['status']}])

    def test_not_reported_is_not_proved(self):
        a = {'status': 'open', 'goals': {'a::returns': 'old', 'b::returns': 'same'}}
        b = {'status': 'open', 'goals': {'b::returns': 'same', 'c::returns': 'new'}}
        rows = callers.compare(a, b)[0]['observations']
        self.assertEqual([(row['goal'], row['before'], row['after']) for row in rows],
                         [('a::returns', 'open', 'not reported'), ('b::returns', 'open', 'open'),
                          ('c::returns', 'not reported', 'open')])

    def test_no_goals_after_an_error_does_not_clear_an_old_goal(self):
        for state in ['incomplete', 'timeout', 'refused']:
            self.assertEqual(callers.compare({'status': 'open', 'goals': callers.refusal(OPEN)}, {'status': state}),
                             ({'status': 'incomplete'}, 2))
        for text in [OPEN + '\nerror: unknown name\n', OPEN + '\n' + OPEN, OPEN.split('    goal')[0], 'error: wrong proof']:
            self.assertIsNone(callers.refusal(text))

    def test_a_changed_proof_is_not_a_regression_in_core(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp, 'a'), Path(tmp, 'b')
            for root in a, b:
                callers.write_tree(root / 'tests/rows', {'src/lib.rt': b'fn f() {}', 'proofs/Lib.antt': root.name.encode()})
            report = {}
            self.assertEqual(callers.review(SimpleNamespace(before=a, after=b, caller=Path('tests/rows')), report), 2)
            self.assertEqual(report, {'status': 'caller changed', 'files': ['proofs/Lib.antt']})

    @unittest.skipUnless(sys.platform.startswith('linux'), 'the release proof kit runs on Linux')
    def test_freeze_vendored_inputs_and_refuse_a_missing_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, 'core')
            vendor = Path(tmp, 'third_party')
            root.mkdir()
            callers.write_tree(vendor, {'src/x.rt': b'first'})
            target = vendor / 'src/x.rt'
            (root / 'x.rt').symlink_to(target)
            files = callers.snapshot(root, ['*'], third_party=vendor)
            target.unlink()
            self.assertEqual(files, {'x.rt': b'first'})
            with self.assertRaises(ValueError):
                callers.snapshot(root, ['*'], third_party=vendor)

    def test_the_change_can_be_in_an_impl_not_the_forwarding_method(self):
        file = 'src/array/traits.rt'
        old = b'impl TryFrom<X> for Y { ghost try_from_gives = { kept }; }'
        change, = callers.findings({file: old}, {file: old.replace(b'kept', b'other')})
        self.assertIn('try_from_gives', change['subject'])
        self.assertEqual(change['file'], 'rattle/library/core/' + file)
        self.assertEqual(change['line'], 1)


class PackageReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for side in ('old', 'new'):
            for name, deps, below in [('prices', [], []), ('ledger', ['prices'], ['prices']),
                                      ('shop', ['ledger'], ['ledger', 'prices'])]:
                manifest = {'name': name, 'version': '1.0.0', 'crates': {name: {'deps': deps}},
                            'packages': {d: {'path': '../' + d, 'version': '1.0.0'} for d in below}}
                callers.write_tree(self.root / side / name, {'Rattle.json': json.dumps(manifest).encode(),
                                                            'src/lib.rt': b'pub fn count() {}'})
        self.routes = {'shop': ['shop', 'ledger', 'prices'], 'ledger': ['ledger', 'prices']}

    def selection(self):
        report = {}
        args = SimpleNamespace(before=self.root / 'old', after=self.root / 'new', library='prices')
        names = callers.discover(args, report)
        return names, report

    def test_find_both_directions_of_a_changed_dependency(self):
        for side in ('old', 'new'):
            with self.subTest(side=side):
                path = self.root / side / 'shop/Rattle.json'
                saved = path.read_text()
                data = json.loads(saved)
                data['crates']['shop']['deps'] = []  # prices still in packages, but not used
                path.write_text(json.dumps(data))
                names, report = self.selection()
                self.assertEqual(names, [Path('ledger'), Path('shop')])
                self.assertEqual(report['library_path'], 'prices')
                self.assertEqual(report['selection'], [
                    {'caller': 'ledger', 'before': [['ledger', 'prices']], 'after': [['ledger', 'prices']]},
                    {'caller': 'shop', ('after' if side == 'old' else 'before'): [['shop', 'ledger', 'prices']]}])
                self.assertIn('not a caller', callers.markdown(dict(report, status='listed')))
                path.write_text(saved)

    def test_disappearing_caller_and_unreadable_graph(self):
        path = self.root / 'new/shop/Rattle.json'
        path.unlink()
        names, report = self.selection()
        self.assertIn(Path('shop'), names)
        self.assertNotIn('after', report['selection'][-1])
        path.write_text('{')
        with self.assertRaisesRegex(ValueError, 'after shop'):
            self.selection()

    def test_one_package_can_contain_a_library_and_its_own_program(self):
        for side in ('old', 'new'):
            (self.root / side / 'prices/src/main.rt').write_text('fn main() {}')
        names, report = self.selection()
        self.assertIn(Path('prices'), names)
        own = next(row for row in report['selection'] if row['caller'] == 'prices')
        self.assertEqual(own['before'], [['prices_main', 'prices']])
        local = callers.freeze(self.root / 'old', Path('prices'), 'prices', self.root / 'local')
        external = callers.freeze(self.root / 'old', Path('shop'), 'prices', self.root / 'external')
        self.assertIn('prices/src/lib.rt', local.fixed)
        self.assertIn('prices/src/lib.rt', external.library)
        self.assertEqual(local.revision, external.revision)

    def test_discovery_refuses_to_pool_different_libraries_with_the_same_name(self):
        import shutil
        shutil.copytree(self.root / 'new', self.root / 'old/unrelated')
        with self.assertRaisesRegex(ValueError, 'different libraries'):
            self.selection()

    def test_explicit_callers_must_use_one_copy_of_one_library(self):
        import shutil
        args = SimpleNamespace(before=self.root / 'old', after=self.root / 'new', library='prices')
        for root in (args.before, args.after):
            shutil.copytree(root, self.root / (root.name + '-copy'))
            shutil.move(self.root / (root.name + '-copy'), root / 'other')
        batch = {'library_path': 'prices'}
        with self.assertRaisesRegex(ValueError, 'different libraries'):
            callers.review_project(args, Path('other/shop'), self.root / 'logs', {}, batch=batch)
        self.assertFalse((self.root / 'logs').exists())

    def test_edit_between_callers_stops_before_the_next_proof(self):
        args = SimpleNamespace(before=self.root / 'old', after=self.root / 'new', library='prices')
        batch = {'library_path': 'prices', 'library_digests': {}}
        for side, root in [('before', args.before), ('after', args.after)]:
            first = callers.freeze(root, Path('ledger'), 'prices', self.root / side)
            batch['library_digests'][side] = first.revision
        source = args.after / 'prices/src/lib.rt'
        original = source.read_bytes()
        source.write_text('pub fn changed() {}')
        with self.assertRaisesRegex(ValueError, 'changed between callers'):
            callers.review_project(args, Path('shop'), self.root / 'logs', {}, batch=batch)
        source.write_bytes(original)
        for root in (args.before, args.after):
            manifest = root / 'prices/Rattle.json'
            manifest.write_text(manifest.read_text() + '\n')
        with self.assertRaisesRegex(ValueError, 'changed between callers'):
            callers.review_project(args, Path('shop'), self.root / 'logs', {}, batch=batch)
        self.assertFalse((self.root / 'logs').exists())

    def test_discovery_never_loads_an_archive_or_follows_a_package_link(self):
        path = self.root / 'old/shop/Rattle.json'
        saved = path.read_text()
        data = json.loads(saved)
        data['packages']['prices'] = {'url': 'https://example.org/prices.zip', 'version': '1.0.0', 'sha256': 'a' * 64}
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'relative path'):
            self.selection()
        path.write_text(saved)
        if sys.platform == 'linux':
            (self.root / 'new/extra').symlink_to(self.root / 'old', target_is_directory=True)
            with self.assertRaisesRegex(ValueError, 'link'):
                self.selection()

    def test_no_caller_is_not_a_successful_proof(self):
        for side in ('old', 'new'):
            for name in ('ledger', 'shop'):
                (self.root / side / name / 'Rattle.json').unlink()
        with self.assertRaisesRegex(ValueError, 'no local caller'):
            self.selection()

    def test_only_the_library_can_differ_even_when_a_caller_is_indirect(self):
        old, new = self.root / 'old', self.root / 'new'
        callers.write_tree(new / 'prices', {'specs/Lib.antt': b'changed'})
        frozen = callers.freeze(new, Path('shop'), 'prices', self.root / 'copy')
        self.assertEqual(frozen.routes, self.routes)
        self.assertEqual(frozen.order, ['prices', 'ledger', 'shop'])
        self.assertIn('prices/specs/Lib.antt', frozen.library)
        self.assertIn('ledger/src/lib.rt', frozen.fixed)
        self.assertIn('prices/Rattle.json', frozen.fixed)
        callers.write_tree(new / 'ledger', {'proofs/Lib.antt': b'changed'})
        result = {}
        code = callers.review_project(SimpleNamespace(before=old, after=new, library='prices'),
                                      Path('shop'), self.root / 'logs', result)
        self.assertEqual((code, result), (2, {'status': 'caller changed', 'files': ['ledger/proofs/Lib.antt']}))

    @unittest.skipUnless(sys.platform == 'linux' and (Path(os.environ.get('RATTLE_COMPILER', '')) / 'prove').is_dir(),
                         'needs a Linux compiler package with the proof kit')
    def test_losing_an_equality_reaches_a_caller_through_a_reexport(self):
        tactic = b'pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n'
        for side, relation in [('old', '≡'), ('new', '≤')]:
            prices = f'pub fn cost(p: u8) -> u8 ensures {{ result {relation} p }} {{ p }}'
            shop = 'pub fn invoice(p: u8) -> u8 ensures { result ≡ p } { ledger::cost(p) }'
            for name, code in [('prices', prices), ('ledger', 'pub use prices::cost;'), ('shop', shop)]:
                callers.write_tree(self.root / side / name, {'src/lib.rt': code.encode(), 'proofs/Lib.antt': tactic})
        args = SimpleNamespace(before=self.root / 'old', after=self.root / 'new', library='prices',
                               package=Path(os.environ['RATTLE_COMPILER']), caller=[Path('shop')], out=self.root, timeout=120)
        report = {}
        self.assertEqual(callers.review_packages(args, report), 1, report)
        project, = report['projects']
        self.assertEqual(report['library_path'], 'prices')
        for side in ('before', 'after'):
            files = callers.snapshot(getattr(args, side), ['prices/**/*'])
            self.assertEqual(report['library_digests'][side], callers.digest(files))
        self.assertEqual(project['observations'], [
            {'goal': 'shop::invoice::returns', 'before': 'proved', 'after': 'open'}])
        summary = callers.markdown(report)
        self.assertIn('shop → ledger → prices', summary)
        self.assertIn('shop/src/lib.rt:', summary)
        self.assertIn('result ≡ p → result ≤ p', summary)

    @unittest.skipUnless(sys.platform == 'linux' and (Path(os.environ.get('RATTLE_COMPILER', '')) / 'prove').is_dir(),
                         'needs a Linux compiler package with the proof kit')
    def test_only_the_lost_equality_restores_the_invoice(self):
        tactic = b'pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n'
        for side, price, other in [('old', 'ensures exact { result ≡ p }', '≡'), ('new', '', '≤')]:
            prices = (f'pub fn cost(p: u8) -> u8 {price} {{ p }} '
                      f'pub fn fee(p: u8) -> u8 ensures /* {{- */ exact {{ result {other} p }} {{ p }}')
            shop = 'pub fn invoice(p: u8) -> u8 ensures { result ≡ p } { ledger::cost(p) }'
            for name, code in [('prices', prices), ('ledger', 'pub use prices::cost;'), ('shop', shop)]:
                callers.write_tree(self.root / side / name, {'src/lib.rt': code.encode(), 'proofs/Lib.antt': tactic})
        args = SimpleNamespace(before=self.root / 'old', after=self.root / 'new', library='prices', restore=2,
                               package=Path(os.environ['RATTLE_COMPILER']), caller=[Path('shop')], out=self.root, timeout=120)
        source = self.root / 'new/prices/src/lib.rt'
        saved = source.read_bytes()
        report = {}
        self.assertEqual(callers.review_packages(args, report), 1, report)
        project, = report['projects']
        good, bad = project['restoration']['trials']
        self.assertEqual((good['owner'], good['recovered']), ('cost', ['shop::invoice::returns']))
        self.assertEqual((bad['owner'], bad['open']), ('fee', ['shop::invoice::returns']))
        self.assertNotEqual(good['library_digest'], project['before']['library_digest'])
        self.assertEqual(project['after']['status'], 'open')
        self.assertEqual(source.read_bytes(), saved)
        self.assertIn('proved again: shop::invoice::returns', callers.markdown(report))
        self.assertIn('still open: shop::invoice::returns', callers.markdown(report))

    def test_the_copy_cannot_hide_a_left_out_or_rejected_input(self):
        old = self.root / 'old'
        empty = old / 'shop/proofs/group/Missing.ANTT'
        empty.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'leave out.*Missing.ANTT'):
            callers.freeze(old, Path('shop'), 'prices', self.root / 'empty')
        empty.rmdir()
        (old / 'ledger/proofs').write_text('not a folder')
        with self.assertRaisesRegex(ValueError, 'plain folder.*proofs'):
            callers.freeze(old, Path('shop'), 'prices', self.root / 'wrong-kind')

    @unittest.skipUnless(sys.platform == 'linux', 'uses a FIFO')
    def test_a_pipe_is_not_an_absent_proof(self):
        old = self.root / 'old'
        (old / 'shop/specs').mkdir()
        os.mkfifo(old / 'shop/specs/Pipe.antt')
        with self.assertRaisesRegex(ValueError, 'regular input.*Pipe.antt'):
            callers.freeze(old, Path('shop'), 'prices', self.root / 'pipe')

    @unittest.skipUnless(sys.platform == 'linux', 'uses a directory link')
    def test_a_link_to_the_temporary_folder_preserves_the_comparison(self):
        real, link = self.root / 'real', self.root / 'link'
        real.mkdir()
        link.symlink_to(real, target_is_directory=True)
        (self.root / 'new/shop/src/lib.rt').write_text('pub fn changed() {}')
        args = SimpleNamespace(before=self.root / 'old', after=self.root / 'new', library='prices')
        for folder in (real, link):
            with self.subTest(folder=folder), unittest.mock.patch.object(tempfile, 'tempdir', str(folder)):
                result = {}
                code = callers.review_project(args, Path('shop'), self.root / 'logs', result)
                self.assertEqual((code, result), (2, {'status': 'caller changed', 'files': ['shop/src/lib.rt']}))

    def test_a_package_must_be_in_the_tree_and_in_the_graph(self):
        old = self.root / 'old'
        manifest = old / 'shop/Rattle.json'
        data = json.loads(manifest.read_text())
        data['crates']['shop']['deps'] = []
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'does not use'):
            callers.freeze(old, Path('shop'), 'prices', self.root / 'unused')
        data['packages']['ledger']['path'] = '../../new/ledger'
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'inside'):
            callers.freeze(old, Path('shop'), 'prices', self.root / 'escape')

    def test_broken_hand_answer_without_an_open_goal(self):
        work = self.root.resolve() / 'old'
        row = dict(reason='error', version=1, severity='error', crate='ledger',
                   message='expected equality', file=str(work / 'ledger/proofs/Lib.antt'), line=15, column=42)
        finish = dict(reason='prove-finished', version=1, target='x86_64-linux', exit_status=101,
                      verdict='refused', errors=1, goals=0)
        order = ['prices', 'ledger', 'shop']
        after = callers.proof_result(map(json.dumps, [row, finish]), 101, self.routes, order)
        callers.locate(after, work, Path('shop'))
        summary, exit_code = callers.compare({'status': 'proved'}, after)
        self.assertEqual((summary, exit_code), ({'status': 'incomplete'}, 2))
        self.assertEqual(after['goals'], {})
        self.assertEqual(after['not_reached'], ['shop'])
        text = callers.markdown(dict(summary, scope='fresh', caller='shop', routes=self.routes, after=after))
        self.assertIn('stopped at: ledger', text)
        self.assertIn('ledger/proofs/Lib.antt:15:42', text)
        self.assertIn('ledger → prices', text)
        self.assertIn('not reached: shop', text)
        self.assertNotIn(str(work), text)
        self.assertNotIn('proved → open', text)

        row.update(crate=None, file='../../kit/Lib.antt')
        unknown = callers.proof_result(map(json.dumps, [row, finish]), 101, self.routes, order)
        callers.locate(unknown, work, Path('shop'))
        self.assertIsNone(unknown['location']['file'])
        self.assertNotIn('not_reached', unknown)

    def proof(self, *goals, **extra):
        code = 101 if goals else 0
        end = dict(reason='prove-finished', version=1, target='x86_64-linux', exit_status=code,
                   verdict='refused' if goals else 'proved', errors=0, goals=len(goals))
        rows = [dict(reason='goal', version=1, id=i, crate=name, declaration='sum', name='returns',
                     status='refused', message='result ≡ total') for i, name in enumerate(goals)]
        return callers.proof_result([json.dumps(row) + '\n' for row in rows + [end | extra]], code, self.routes,
                                    ['prices', 'ledger', 'shop'])

    def test_same_goal_names_do_not_mix_crates_or_invent_coverage(self):
        good = self.proof(checked=[{'crate': 'ledger', 'declaration': 'sum'}])
        bad = self.proof('shop', 'ledger')
        comparison, code = callers.compare(good, bad)
        self.assertEqual(code, 1)
        self.assertEqual(comparison['observations'], [
            {'goal': 'ledger::sum::returns', 'before': 'proved', 'after': 'open'},
            {'goal': 'shop::sum::returns', 'before': 'not reported', 'after': 'open'}])
        self.assertEqual(callers.compare(self.proof('prices'), bad)[1], 2)

    def test_stopping_at_the_middle_crate_does_not_clear_the_top_goal(self):
        stopped = self.proof('ledger')
        self.assertEqual(stopped['not_reached'], ['shop'])
        diff, code = callers.compare(self.proof('shop'), stopped)
        self.assertEqual(code, 1)
        self.assertIn({'goal': 'shop::sum::returns', 'before': 'open', 'after': 'not reported'}, diff['observations'])

    def test_json_booleans_and_floats_cannot_confirm_a_proof(self):
        for key, value in dict(version=1, goals=0, errors=0, exit_status=0).items():
            for bad in (bool(value), float(value)):
                with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                    self.proof(**{key: bad})
        with self.assertRaises(ValueError):
            self.proof('ledger', goals=True)

    def test_require_a_reason_but_skip_future_record_kinds(self):
        final = dict(reason='prove-finished', version=1, target='x86_64-linux', exit_status=0,
                     verdict='proved', errors=0, goals=0)
        for reason in (None, '', 42, 'new-event'):
            rows = map(json.dumps, [dict(version=1, reason=reason), final])
            if reason == 'new-event':
                self.assertEqual(callers.proof_result(rows, 0, self.routes, ['shop'])['status'], 'proved')
            else:
                with self.assertRaisesRegex(ValueError, 'reason'):
                    callers.proof_result(rows, 0, self.routes, ['shop'])

    def test_proof_evidence_belongs_to_this_graph(self):
        for crate, declaration in [('unrelated', 'sum'), ('shop', ''), ('ledger', ' ')]:
            with self.subTest(crate=crate, declaration=declaration), self.assertRaisesRegex(ValueError, 'checked'):
                self.proof(checked=[dict(crate=crate, declaration=declaration)])
        with self.assertRaisesRegex(ValueError, 'outside the proof graph'):
            self.proof('unrelated')

    def test_no_positive_verdict_from_a_partial_run_or_an_assumption(self):
        for extra in (dict(assumed=['ffi']), dict(axioms=['choice']), dict(taken=['prices']),
                      dict(errors_found=4), dict(left_out=1)):
            with self.subTest(extra=extra):
                self.assertEqual(callers.compare(self.proof(), self.proof(**extra))[1], 2)
        for extra in (dict(exit_status=101), dict(target='elsewhere'), dict(goals=1), dict(version=42)):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.proof(**extra)
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            self.proof('shop', 'shop')
        with self.assertRaises(ValueError):
            callers.proof_result([], 0, self.routes, [])


COMPILER = '''#!%s
"""A stand-in: core's contracts are the text of its sources and specs, and `replace_array` needs the word KEPT in them."""
import sys
from pathlib import Path
step, args = sys.argv[1], sys.argv[2:]
after = lambda flag: [b for a, b in zip(args, args[1:]) if a == flag]
last = Path(args[-1]).read_text()
if step == 'contracts' and args[-1].startswith('library/core/'):
    last += ''.join(Path(a.split('=')[1]).read_text() for a in after('--antt'))
if 'BAD_' + step.upper() in last:
    sys.exit(print(%r) or 1)
if step == 'theorem':
    last += Path(after('--contracts')[0]).read_text()
    if 'KEPT' not in last:
        sys.exit(print(%r) or 1)
for name in after('--output') + after('--codegen-output') + after('--export-output'):
    if 'NO_' + step.upper() not in last:
        Path(name).write_text(last)
'''


@unittest.skipIf(sys.platform == 'win32', 'the stand-in compiler is a script')
class Review(unittest.TestCase):
    """The whole of `review`, with a stand-in for the kit and its compiler."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp, self.whole, self.count = Path(tmp.name), True, 0
        compiler = self.tmp / 'compiler'
        compiler.write_text(COMPILER % (sys.executable, OPEN, OPEN))
        compiler.chmod(0o755)
        for name in ['source/bazel/x', 'logic.hashes', 'prebuilt/checked_logic']:
            (self.tmp / 'kit' / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tmp / 'kit' / name).write_text('')
        out = callers.cargo._PROVE_BIN + '/library/core/core.'
        def rule(step, kinds, *flags):
            writes = [out + kind for kind in kinds]
            words = [w for pair in zip(flags, writes) for w in pair]
            return {'label': '//library/core:core', 'writes': writes, 'args': [step, *words, 'library/core/src/lib.rt']}
        kit = SimpleNamespace(
            compiler_path=compiler, json_sha='', data={'compiler_sha256': ''}, p=lambda rel: self.tmp / 'kit' / rel,
            recipe=[rule('interface', ['rti', 'rtc'], '--output', '--codegen-output'),
                    rule('bodies', ['rtb'], '--output'), rule('contracts', ['contracts'], '--output')],
            logic_words=lambda *a: [], check_replay=lambda: None, still_whole=lambda: self.whole)
        kit.recipe[2]['args'][1:1] = ['--antt', 'Gone.antt=library/core/specs/Gone.antt']  # only the release has it
        patch = unittest.mock.patch.object(callers.cargo.Kit, 'load', lambda *a, **k: kit)
        patch.start()
        self.addCleanup(patch.stop)

    def review(self, old, new, caller='', builds=('', ''), build='rattle_library(name = "rows")'):
        self.count += 1
        root = self.tmp / str(self.count)
        for name, spec, core in (('a', old, builds[0]), ('b', new, builds[1])):
            callers.write_tree(root / name, {
                'src/lib.rt': b'', 'BUILD.bazel': core.encode(), 'specs/It.antt': spec.encode(),
                'tests/rows/src/lib.rt': caller.encode(),
                'tests/rows/BUILD.bazel': ('load("//bazel:rules.bzl", "rattle_library")\n' + build).encode()})
        (root / 'out').mkdir()
        report = {}
        args = SimpleNamespace(before=root / 'a', after=root / 'b', caller=Path('tests/rows'), out=root / 'out',
                               package=self.tmp, timeout=60)
        return callers.review(args, report), report

    def test_each_side_is_checked_with_its_own_core(self):
        for old, new, states in [('KEPT', '', ('proved', 'open')), ('', 'KEPT', ('open', 'proved'))]:
            with self.subTest(states):
                code, report = self.review(old, new)
                self.assertEqual((code, report['before']['status'], report['after']['status']), (1, *states))
        self.assertEqual(self.review('KEPT', 'KEPT')[0], 0)

    def test_a_step_that_failed_or_wrote_nothing_is_no_verdict(self):
        for word in ['BAD_TYPING', 'NO_TYPING', 'BAD_CONTRACTS', 'NO_THEOREM']:
            with self.subTest(word):
                code, report = self.review('KEPT', 'KEPT', caller='// ' + word)
                self.assertEqual((code, report['status']), (2, 'incomplete'))
                self.assertNotIn('goals', report['after'])

    def test_what_it_does_not_compare_is_refused(self):
        for how in [{'builds': ('', 'x')}, {'build': 'rattle_library(name = "rows", axioms = ["a"])'}]:
            with self.subTest(how), self.assertRaises(ValueError):
                self.review('KEPT', 'KEPT', **how)
        self.whole = False
        with self.assertRaises(ValueError):
            self.review('KEPT', 'KEPT')
