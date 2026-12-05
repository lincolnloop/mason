"""Where the store is: one setting for every project (docs/workflows.md §13.9)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from artifacts import paths, results, run

from . import ROOT
from .fixtures import SHA_A

REPO = 'example/project'
SCRIPT = ROOT / 'bin' / 'artifact'


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / 'home'
        self.env = {'HOME': str(self.home), 'XDG_CONFIG_HOME': str(self.tmp / 'config')}

    def tearDown(self) -> None:
        self._tmp.cleanup()
        shutil.rmtree(paths.config_home(), ignore_errors=True)

    def config(self, text: str, env: dict[str, str] | None = None) -> None:
        path = paths.config_file(env if env is not None else self.env)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def test_the_default_is_the_data_directory(self) -> None:
        self.assertEqual(paths.results_home(self.env), paths.data_home(self.env) / 'results')
        self.assertEqual(
            paths.results('acme/app', self.env), paths.data_home(self.env) / 'results/acme/app'
        )

    def test_a_setting_moves_it_for_every_project(self) -> None:
        self.config("[store]\npath = '~/Archive/mason-results'\n")
        self.assertEqual(paths.results_home(self.env), self.home / 'Archive/mason-results')
        self.assertEqual(
            paths.results('acme/app', self.env), self.home / 'Archive/mason-results/acme/app'
        )
        self.config(f"[store]\npath = '{self.tmp / 'store'}'\n")
        self.assertEqual(paths.results_home(self.env), self.tmp / 'store')
        self.config('[other]\nx = 1\n')  # no [store]: the default
        self.assertEqual(paths.results_home(self.env), paths.data_home(self.env) / 'results')

    def test_the_variable_overrides_the_setting(self) -> None:
        self.config("[store]\npath = '/elsewhere'\n")
        env = {**self.env, 'MASON_RESULTS_HOME': str(self.tmp / 'once')}
        self.assertEqual(paths.results_home(env), self.tmp / 'once')
        self.assertEqual(
            paths.results_home({**self.env, 'MASON_RESULTS_HOME': '~/r'}), self.home / 'r'
        )

    def test_malformed(self) -> None:
        for text, message in (
            ("[store]\npath = 'relative/dir'\n", 'absolute'),
            ('[store]\npath = 3\n', 'absolute'),
            ('not toml [', 'config.toml'),
        ):
            with self.subTest(text=text):
                self.config(text)
                with self.assertRaisesRegex(ValueError, message):
                    paths.results_home(self.env)
        with self.assertRaisesRegex(ValueError, 'MASON_RESULTS_HOME'):
            paths.results_home({**self.env, 'MASON_RESULTS_HOME': 'relative'})

    def test_a_bad_setting_is_refused_not_a_crash(self) -> None:
        self.config("[store]\npath = 'relative'\n", env=dict(os.environ))
        with self.assertRaisesRegex(results.ResultError, 'absolute'):
            results.listing(REPO)
        with self.assertRaisesRegex(results.ResultError, 'absolute'):
            results.load(REPO, 'dependency-report', '2026-10')
        listed = self.mason('results', '--project', REPO)
        self.assertEqual(listed.returncode, 1)
        self.assertIn('absolute', listed.stderr)
        checked = self.mason('doctor')
        self.assertIn('store', checked.stderr + checked.stdout)

    def test_saved_and_read_where_the_variable_says(self) -> None:
        store = self.tmp / 'store'
        env = {**os.environ, 'MASON_RESULTS_HOME': str(store)}
        directory, _ = run.start(self.tmp / 'runs', 'dependency-report', REPO, SHA_A, env={})
        body = directory / 'body.md'
        body.write_text('# Report\n', encoding='utf-8')
        saved = results.save(directory / 'run.json', '2026-10', [body], body, 'Report', env)
        self.assertEqual(saved, store / REPO / 'dependency-report' / '2026-10')
        self.assertEqual([r.key for r in results.listing(REPO, env=env)], ['2026-10'])
        self.assertEqual(results.listing(REPO), [])  # not in the default store
        listed = self.mason('results', '--project', REPO, env=env)
        self.assertIn('dependency-report/2026-10', listed.stdout)

    def mason(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, '-I', str(SCRIPT), *args],
            capture_output=True, text=True, check=False, env=env or dict(os.environ),
        )  # fmt: skip


if __name__ == '__main__':
    unittest.main()
