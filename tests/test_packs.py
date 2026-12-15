"""Packs: mason finds them, adds what they bring, and never depends on one (packs.py)."""

import ast
import os
import re
import subprocess
import sys
import unittest

from artifacts import doctor, packs, validate

from . import ROOT

ENGINE = ROOT / 'lib' / 'artifacts'
PACKS = sorted(p.name for p in (ROOT / 'lib').glob('mason_*') if p.is_dir())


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
                        self.assertNotIn(name.split('.')[0], PACKS)

    def test_the_engine_names_no_packs_workflow(self) -> None:
        # In what it runs, that is: a docstring or a comment may use one as an example.
        workflows = [skill for pack in packs.installed().packs for skill in pack.skills]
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

    def test_each_pack_in_this_repository_is_declared(self) -> None:
        declared = {pack.name for pack in packs.installed().packs}
        self.assertEqual(packs.installed().problems, ())
        self.assertIn('dependencies', declared)
        self.assertEqual(len(declared), len(PACKS))


class RegistryTests(unittest.TestCase):
    def test_what_a_pack_brings(self) -> None:
        self.assertIn('assessment/1', packs.validators())
        self.assertIn('outcomes', packs.schema_pages())
        self.assertIn('assessment/1', packs.changes())
        self.assertIn('$.schema', validate({'schema': 'nothing/1'})[0])
        self.assertTrue(any('assessment/1' in e or e.startswith('$.') for e in validate(
            {'schema': 'assessment/1'})))  # fmt: skip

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
        self.assertIn('assessment', listed.stdout.split())
        page = mason('schema', 'dependency-report')
        self.assertTrue(page.stdout.startswith('#'))
        refused = mason('deps-diff', '--base', 'HEAD')
        self.assertEqual(refused.returncode, 1)
        self.assertIn('--pip or --npm', refused.stderr)


class NamesTests(unittest.TestCase):
    def test_the_pack_skills_exist(self) -> None:
        for pack in packs.installed().packs:
            for skill in pack.skills:
                with self.subTest(pack=pack.name, skill=skill):
                    self.assertTrue((ROOT / 'skills' / skill / 'SKILL.md').is_file())


if __name__ == '__main__':
    unittest.main()
