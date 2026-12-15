"""Packs: mason finds them, adds what they bring, and never depends on one (packs.py)."""

import argparse
import ast
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import unittest
from collections.abc import Callable
from typing import Any
from unittest import mock

from artifacts import cli, doctor, packs, validate

from . import ROOT

ENGINE = ROOT / 'lib' / 'artifacts'
# The pack mason's tests run against (tests/pack); the real ones are in mason-packs.
TEST_PACK = ROOT / 'tests' / 'pack' / 'mason_example'


class BoundaryTests(unittest.TestCase):
    def test_the_engine_never_imports_a_pack(self) -> None:
        for path in sorted(ENGINE.glob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    names = [node.module]
                for name in names:
                    with self.subTest(module=path.name, imports=name):
                        self.assertFalse(name.startswith('mason_'))

    def test_a_pack_uses_only_the_api(self) -> None:
        # mason-packs holds its own packs to this too.
        for path in sorted(TEST_PACK.glob('*.py')):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module]
                    if node.module == 'artifacts':
                        names = [f'artifacts.{alias.name}' for alias in node.names]
                else:
                    continue
                for name in names:
                    if name.split('.')[0] == 'artifacts':
                        with self.subTest(module=f'{path.parent.name}/{path.name}', imports=name):
                            self.assertEqual(name, 'artifacts.api')

    def test_the_api_names_what_it_exports(self) -> None:
        from artifacts import api

        self.assertEqual(sorted(api.__all__), sorted(set(api.__all__)))
        for name in api.__all__:
            with self.subTest(name=name):
                self.assertTrue(hasattr(api, name))

    def test_the_engine_names_no_packs_workflow(self) -> None:
        # In what it runs, that is: a docstring or a comment may use one as an example.
        # The packs' workflows, as the stand-ins the tests use for them (tests/skills).
        workflows = [d.name for d in (ROOT / 'tests' / 'skills').iterdir() if d.is_dir()]
        self.assertTrue(workflows)
        named = re.compile(r'(?<![\w-])(' + '|'.join(map(re.escape, workflows)) + r')(?![\w-])')
        for path in sorted(ENGINE.glob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            docstrings = {
                id(node.body[0].value)
                for node in ast.walk(tree)
                if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef)
                and node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
            }
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and id(node) not in docstrings
                    and (found := named.search(node.value))
                ):
                    with self.subTest(module=path.name, line=node.lineno):
                        self.fail(f'names {found.group(1)}: {node.value[:80]!r}')

    def test_the_test_pack_is_found_by_its_entry_point(self) -> None:
        self.assertEqual(packs.installed().problems, ())
        self.assertEqual([pack.name for pack in packs.installed().packs], ['example'])


class RegistryTests(unittest.TestCase):
    def test_what_a_pack_brings(self) -> None:
        self.assertIn('tally/1', packs.validators())
        self.assertIn('tally', packs.schema_pages())
        self.assertIn('tally/1', packs.changes())
        self.assertIn('$.schema', validate({'schema': 'nothing/1'})[0])
        self.assertTrue(validate({'schema': 'tally/1'}))

    def test_doctor_checks_each_pack(self) -> None:
        pack = packs.Pack(name='old', requires='>=0.1,<0.2')
        found = packs.Installed((pack,), (('broken', 'ImportError: x'),))
        checks = {c.name: c for c in doctor.check_packs(found, '0.9.0')}
        self.assertEqual(checks['pack old'].status, doctor.FAIL)
        self.assertIn('needs mason >=0.1,<0.2', checks['pack old'].detail)
        self.assertEqual(checks['pack broken'].status, doctor.FAIL)
        ok = doctor.check_packs(packs.Installed((packs.Pack('new', '>=0.9'),), ()), '0.9.0')
        self.assertEqual(ok[0].status, doctor.OK)

    def test_a_packs_commands_and_schemas_through_mason(self) -> None:
        def mason(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), *args],
                capture_output=True, text=True, check=False, env=dict(os.environ),
            )  # fmt: skip

        listed = mason('schema')
        self.assertIn('tally', listed.stdout.split())
        page = mason('schema', 'tally')
        self.assertTrue(page.stdout.startswith('# `tally/1`'))
        self.assertEqual(json.loads(mason('example-tally', 'a', 'a').stdout), {'counts': {'a': 2}})
        refused = mason('example-tally')
        self.assertEqual(refused.returncode, 1)
        self.assertIn('give at least one name', refused.stderr)


def _parser() -> tuple[argparse.ArgumentParser, Any]:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command')
    commands.add_parser('validate')
    return parser, commands


def _adds(*names: str) -> Callable[[Any], dict[str, Any]]:
    def register(commands: Any) -> dict[str, Any]:
        for name in names:
            commands.add_parser(name)
        return {name: lambda args: 'ran\n' for name in names}

    return register


class BrokenPackTests(unittest.TestCase):
    """A pack that fails doesn't stop mason, or the packs that work."""

    def installed(self, *found: packs.Pack) -> Any:
        return mock.patch.object(packs, 'installed', return_value=packs.Installed(found, ()))

    def test_a_clash_or_a_failure_is_reported_and_the_rest_added(self) -> None:
        def fails(commands: Any) -> dict[str, Any]:
            raise RuntimeError('no')

        found = (
            packs.Pack('good', '>=0.9', commands=_adds('good-one')),
            packs.Pack('clash', '>=0.9', commands=_adds('clash-one', 'validate')),
            packs.Pack('fails', '>=0.9', commands=fails),
        )
        with self.installed(*found):
            added, failed = packs.add_commands(_parser()[1])
        self.assertEqual(set(added), {'good-one'})
        self.assertEqual([name for name, _ in failed], ['clash', 'fails'])
        self.assertIn('validate', failed[0][1])
        checks = {
            c.name: c for c in doctor.check_packs(packs.Installed(found, ()), '0.9.0', failed)
        }
        self.assertEqual(checks['pack good'].status, doctor.OK)
        self.assertEqual(checks['pack clash'].status, doctor.FAIL)
        self.assertIn('RuntimeError: no', checks['pack fails'].detail)

    def test_mason_runs_with_a_broken_pack(self) -> None:
        found = (packs.Pack('clash', '>=0.9', commands=_adds('clash-one', 'validate')),)
        stderr = io.StringIO()
        with self.installed(*found), contextlib.redirect_stderr(stderr):
            self.assertEqual(cli.main(['clash-one']), 1)
        self.assertIn('mason clash-one: its pack failed to load', stderr.getvalue())
        self.assertIn('mason: pack clash:', stderr.getvalue())

    def test_a_validator_that_raises_is_an_error_not_a_crash(self) -> None:
        def raises(artifact: Any) -> list[str]:
            return artifact['missing']

        found = (packs.Pack('faulty', '>=0.9', schemas={'faulty/1': raises}),)
        with self.installed(*found):
            errors = validate({'schema': 'faulty/1'})
        self.assertEqual(len(errors), 1)
        self.assertIn("faulty/1's validator failed (KeyError", errors[0])


class NamesTests(unittest.TestCase):
    def test_the_pack_skills_exist(self) -> None:
        for pack in packs.installed().packs:
            for skill in pack.skills:
                with self.subTest(pack=pack.name, skill=skill):
                    self.assertTrue((ROOT / 'tests' / 'skills' / skill / 'SKILL.md').is_file())


if __name__ == '__main__':
    unittest.main()
