import json
import shutil
import sqlite3
import subprocess
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from artifacts import api, kv, paths, results, run, stored

from . import ROOT

SCRIPT = ROOT / 'bin' / 'artifact'
REPO = 'owner/kv'
SHA = 'a' * 40
NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)


def clean() -> None:
    shutil.rmtree(paths.results(REPO), ignore_errors=True)
    shutil.rmtree(paths.project_state(REPO), ignore_errors=True)


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        clean()
        self.addCleanup(clean)
        self.values = kv.store(REPO, 'example')

    def test_set_get_and_delete(self) -> None:
        self.assertIsNone(self.values.get('stopped/run-1'))
        self.assertFalse(self.values.path.exists())  # reading creates nothing
        record = {'pr': 40, 'alerts_not_covered': [3, 5], 'note': 'é'}
        self.values.set('stopped/run-1', record)
        self.assertEqual(self.values.get('stopped/run-1'), record)
        self.values.set('stopped/run-1', [1])  # replaces
        self.assertEqual(self.values.get('stopped/run-1'), [1])
        self.assertEqual(self.values.get('other', 'default'), 'default')
        self.assertTrue(self.values.delete('stopped/run-1'))
        self.assertFalse(self.values.delete('stopped/run-1'))
        self.assertEqual(self.values.path.parent, paths.results(REPO))

    def test_falsy_values_are_values(self) -> None:
        for value in (None, 0, False, '', [], {}):
            self.values.set('k', value)
            self.assertEqual(self.values.get('k', 'missing'), value)

    def test_keys_by_prefix(self) -> None:
        for key in ('stopped/b', 'stopped/a', 'cursor', 'stoppedx'):
            self.values.set(key, 1)
        self.assertEqual(self.values.keys(), ['cursor', 'stopped/a', 'stopped/b', 'stoppedx'])
        self.assertEqual(self.values.keys('stopped/'), ['stopped/a', 'stopped/b'])
        with self.assertRaisesRegex(kv.KVError, 'a prefix'):
            self.values.keys('../x')

    def test_each_pack_has_its_own_values_in_each_project(self) -> None:
        self.values.set('k', 'example')
        other = kv.store(REPO, 'other')
        self.assertIsNone(other.get('k'))
        other.set('k', 'other')
        self.assertEqual(self.values.get('k'), 'example')
        self.assertEqual(self.values.path, other.path)
        elsewhere = kv.store('owner/elsewhere', 'example')
        self.addCleanup(shutil.rmtree, paths.results('owner/elsewhere'), True)
        self.assertIsNone(elsewhere.get('k'))

    def test_expiry(self) -> None:
        self.values.set('marker', 1, expires=timedelta(hours=1), now=NOW)
        self.values.set('kept', 2, now=NOW)
        later = NOW + timedelta(hours=2)
        self.assertEqual(self.values.get('marker', now=NOW + timedelta(minutes=59)), 1)
        self.assertIsNone(self.values.get('marker', now=later))
        self.assertEqual(self.values.keys(now=later), ['kept'])
        self.values.set('another', 3, now=later)  # a write clears what has expired
        with sqlite3.connect(self.values.path) as db:
            held = [k for (k,) in db.execute('SELECT key FROM kv ORDER BY key')]
        self.assertEqual(held, ['another', 'kept'])
        entries = dict((k, e) for k, _, e in self.values.entries(now=NOW))
        self.assertIsNone(entries['kept'])
        with self.assertRaisesRegex(kv.KVError, 'in the future'):
            self.values.set('k', 1, expires=timedelta(0))

    def test_durations(self) -> None:
        self.assertEqual(kv.duration('30d'), timedelta(days=30))
        self.assertEqual(kv.duration('12h'), timedelta(hours=12))
        self.assertEqual(kv.duration('45m'), timedelta(minutes=45))
        for bad in ('', '0d', '1w', 'd', '-1d', '1.5h'):
            with self.subTest(bad=bad), self.assertRaisesRegex(kv.KVError, 'an expiry'):
                kv.duration(bad)

    def test_bad_keys(self) -> None:
        for bad in ('', '/a', 'a/', 'a//b', '../a', 'a b', '.hidden', 'x' * 201, 3, None):
            with self.subTest(key=bad), self.assertRaisesRegex(kv.KVError, 'a key is'):
                self.values.set(bad, 1)  # type: ignore[arg-type]
        self.values.set('Run_1.json/part-2', 1)

    def test_bad_packs_and_projects(self) -> None:
        for bad in ('', 'Example', '../x', 'a/b'):
            with self.subTest(pack=bad), self.assertRaisesRegex(kv.KVError, 'a pack is'):
                kv.store(REPO, bad)
        with self.assertRaises(kv.KVError):
            kv.store('no-group', 'example')

    def test_values_must_be_small_json(self) -> None:
        with self.assertRaisesRegex(kv.KVError, 'not JSON'):
            self.values.set('k', {1, 2})
        with self.assertRaisesRegex(kv.KVError, 'not JSON'):
            self.values.set('k', float('nan'))
        self.values.set('k', 'x' * (kv.MAX_VALUE - 2))  # with its quotes, exactly the limit
        with self.assertRaisesRegex(kv.KVError, 'over 8192: keep a record here'):
            self.values.set('k', 'x' * (kv.MAX_VALUE - 1))
        self.assertEqual(len(self.values.get('k')), kv.MAX_VALUE - 2)

    def test_a_pack_keeps_a_limited_number_of_values(self) -> None:
        with sqlite3.connect(self.values.path.parent.mkdir(parents=True) or self.values.path) as db:
            db.execute(kv.SCHEMA)
            db.executemany(
                'INSERT INTO kv VALUES (?, ?, ?, ?, NULL)',
                [('example', f'k{i}', '1', '2026-12-17T00:00:00Z') for i in range(kv.MAX_KEYS)],
            )
        with self.assertRaisesRegex(kv.KVError, f'already keeps {kv.MAX_KEYS} values'):
            self.values.set('one-more', 1)
        self.values.set('k1', 2)  # replacing one is fine
        kv.store(REPO, 'other').set('one-more', 1)  # the limit is each pack's
        self.values.delete('k2')
        self.values.set('one-more', 1)

    def test_a_damaged_store_is_refused_not_fatal(self) -> None:
        self.values.path.parent.mkdir(parents=True)
        self.values.path.write_text('not a database')
        with self.assertRaisesRegex(kv.KVError, 'pack-state.sqlite3'):
            self.values.set('k', 1)
        with self.assertRaisesRegex(kv.KVError, 'pack-state.sqlite3'):
            self.values.get('k')

    def test_the_store_is_not_listed_as_a_result(self) -> None:
        self.values.set('k', 1)
        self.assertEqual(results.listing(REPO), [])

    def test_the_api_offers_it(self) -> None:
        self.assertIs(api.key_value_store, kv.store)
        self.assertIs(api.KVError, kv.KVError)
        self.assertNotIn('runs_directory', api.__all__)


class StoredTests(unittest.TestCase):
    def setUp(self) -> None:
        clean()
        self.addCleanup(clean)

    def keep(self, workflow: str, key: str, data: object, when: datetime) -> None:
        run_dir, _ = run.start(paths.runs(REPO), workflow, REPO, SHA, env={}, now=when)
        (run_dir / 'data.json').write_text(json.dumps(data), encoding='utf-8')
        (run_dir / 'notes.txt').write_text('read me', encoding='utf-8')
        results.save(
            run_dir / 'run.json',
            key,
            [run_dir / 'data.json', run_dir / 'notes.txt'],
            None,
            f'{workflow} {key}',
            now=when,
        )

    def test_reading_a_workflows_results(self) -> None:
        self.assertEqual(stored.stored_results(REPO, 'example-report'), [])
        self.assertIsNone(stored.latest_result(REPO, 'example-report'))
        tally = {
            'schema': 'tally/1',
            'project': REPO,
            'produced_by': {'skill': 'example-report', 'automation_sha': SHA},
            'counts': {'a': 1},
        }
        self.keep('example-report', '2026-11', [tally], NOW)
        self.keep(
            'example-report', '2026-10', [{**tally, 'counts': {'a': 2}}], NOW + timedelta(hours=1)
        )
        self.keep('example-investigation', 'fp', [tally], NOW)
        found = stored.stored_results(REPO, 'example-report')
        self.assertEqual([r.key for r in found], ['2026-11', '2026-10'])  # oldest saved first
        latest = stored.latest_result(REPO, 'example-report')
        self.assertEqual(latest.key, '2026-10')
        self.assertEqual(latest.title, 'example-report 2026-10')
        self.assertEqual(latest.run['produced_by']['skill'], 'example-report')
        self.assertTrue(latest.saved_at.startswith('2026-12-17T11:00'))
        self.assertEqual(latest.artifacts('tally/1')[0]['counts'], {'a': 2})
        self.assertEqual(latest.file('notes.txt'), 'read me')
        with self.assertRaisesRegex(api.ResultError, 'has no finding/2: it holds tally/1'):
            latest.artifacts('finding/2')
        with self.assertRaisesRegex(api.ResultError, 'has no file'):
            latest.file('../meta.json')
        with self.assertRaisesRegex(api.ResultError, 'has no file'):
            latest.file('meta.json')
        self.assertEqual(stored.stored_result(REPO, 'example-report', '2026-11').key, '2026-11')
        self.assertIsNone(stored.stored_result(REPO, 'example-report', '2025-01'))
        self.assertFalse(hasattr(latest, 'path'))  # where it is kept is not the pack's concern


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        clean()
        self.addCleanup(clean)

    def mason(self, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-I', str(SCRIPT), 'kv', *args],
            capture_output=True, text=True, input=stdin, check=False,
        )  # fmt: skip

    def a_run(self, workflow: str) -> Path:
        run_dir, _ = run.start(paths.runs(REPO), workflow, REPO, SHA, env={})
        return run_dir / 'run.json'

    def test_a_skill_keeps_values_for_its_own_pack(self) -> None:
        mine = self.a_run('example-report')  # shipped by the example pack (tests/pack)
        kept = self.mason('set', 'cursor', '{"page": 2}', '--run', str(mine), '--expires', '30d')
        self.assertEqual(kept.returncode, 0, kept.stderr)
        self.assertIn('for the example pack', kept.stdout)
        got = self.mason('get', 'cursor', '--run', str(mine))
        self.assertEqual(json.loads(got.stdout), {'page': 2})
        self.assertEqual(kv.store(REPO, 'example').get('cursor'), {'page': 2})
        piped = self.mason('set', 'stopped/r1', '-', '--run', str(mine), stdin='[1, 2]')
        self.assertEqual(piped.returncode, 0, piped.stderr)
        listed = self.mason('list', 'stopped/', '--run', str(mine))
        self.assertRegex(listed.stdout, r'^stopped/r1  set \S+\n$')
        self.assertEqual(self.mason('delete', 'cursor', '--run', str(mine)).returncode, 0)
        missing = self.mason('get', 'cursor', '--run', str(mine))
        self.assertEqual((missing.returncode, missing.stdout), (1, ''))
        self.assertIn('no value for cursor', missing.stderr)

    def test_the_developer_looks_at_a_packs_values(self) -> None:
        kv.store(REPO, 'example').set('k', 1)
        listed = self.mason('list', '--project', REPO, '--pack', 'example')
        self.assertTrue(listed.stdout.startswith('k  set '), listed.stderr)
        refused = self.mason('set', 'k', '2', '--project', REPO, '--pack', 'example')
        self.assertEqual(refused.returncode, 1)
        self.assertIn('from a run', refused.stderr)
        self.assertEqual(
            self.mason('delete', 'k', '--project', REPO, '--pack', 'example').returncode, 0
        )

    def test_refusals(self) -> None:
        mine = str(self.a_run('example-report'))
        theirs = str(self.a_run('skill-changes'))  # mason's own skill: no pack
        for args, said in (
            (('get', 'k'), 'give the run'),
            (('get', 'k', '--run', mine, '--pack', 'other'), 'without --pack'),
            (('get', '--run', mine), 'give the key'),
            (('set', 'k', '--run', mine), 'give the value'),
            (('set', 'k', 'nope', '--run', mine), 'not JSON'),
            (('set', 'k', '1', '--run', mine, '--expires', '1w'), 'an expiry'),
            (('set', '../k', '1', '--run', mine), 'a key is'),
            (('set', 'k', '"' + 'x' * kv.MAX_VALUE + '"', '--run', mine), 'over 8192'),
            (('list', 'k', '1', '--run', mine), 'takes a prefix'),
            (('get', 'k', '--run', theirs), 'is not a pack'),
            (('get', 'k', '--run', '/nonexistent/run.json'), ''),
        ):
            with self.subTest(args=args):
                result = self.mason(*args)
                self.assertEqual(result.returncode, 1 if said else result.returncode, result.stderr)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(said, result.stderr)


if __name__ == '__main__':
    unittest.main()
