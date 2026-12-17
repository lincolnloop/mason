"""`mason pack`: packs installed outside mason's environment (pack_install.py), and loaded from
there (packs.py)."""

import contextlib
import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from artifacts import pack_install, packs, paths

PACK_SOURCE = """
from artifacts.packs import Pack

PACK = Pack(name={name!r}, requires={requires!r}, skills=('fake-skill',))
"""


def fake_uv(
    module: str = 'mason_fake',
    name: str = 'fake',
    requires: str = '>=0.1',
    points: bool = True,
    extra: str | None = None,
) -> Any:
    """What `uv pip install --target` would leave for a pack: its module and its metadata."""

    def run(source: str, target: Path) -> subprocess.CompletedProcess[str]:
        (target / module).mkdir(parents=True)
        (target / module / '__init__.py').write_text(
            PACK_SOURCE.format(name=name, requires=requires)
        )
        info = target / f'{module}-0.1.0.dist-info'
        info.mkdir()
        (info / 'METADATA').write_text(f'Metadata-Version: 2.1\nName: {module}\nVersion: 0.1.0\n')
        if points:
            (info / 'entry_points.txt').write_text(f'[mason.packs]\n{name} = {module}:PACK\n')
        if extra:
            (target / extra).mkdir()
        return subprocess.CompletedProcess([], 0, '', '')

    return run


def failing_uv(source: str, target: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], 2, '', 'error: no such repository')


class Clean(unittest.TestCase):
    def setUp(self) -> None:
        self.path = list(sys.path)
        packs.installed.cache_clear()

    def tearDown(self) -> None:
        shutil.rmtree(paths.packs_home(), ignore_errors=True)
        sys.path[:] = self.path
        for module in [m for m in sys.modules if m.startswith('mason_fake')]:
            del sys.modules[module]
        packs.installed.cache_clear()


class InstallTests(Clean):
    def test_install_list_and_remove(self) -> None:
        said = pack_install.install('git+https://example.org/fake@v1', run=fake_uv())
        self.assertIn('mason-fake: installed from git+https://example.org/fake@v1', said)
        self.assertIn('declaring fake', said)
        record = pack_install.record()
        self.assertEqual(record['mason-fake']['source'], 'git+https://example.org/fake@v1')
        self.assertEqual(record['mason-fake']['packs'], ['fake'])
        self.assertTrue((paths.packs_home() / 'mason-fake' / 'mason_fake').is_dir())
        self.assertIn('fake', [p.name for p in packs.installed().packs])
        self.assertIn('git+https://example.org/fake@v1', pack_install.listing())
        # By the pack's name or its package's.
        self.assertEqual(pack_install.remove('fake'), 'mason-fake: removed\n')
        self.assertEqual(pack_install.record(), {})
        self.assertFalse((paths.packs_home() / 'mason-fake').exists())

    def test_installed_again_replaces_it(self) -> None:
        pack_install.install('./fake', run=fake_uv())
        pack_install.install('git+https://example.org/fake@v2', run=fake_uv())
        self.assertEqual(list(pack_install.record()), ['mason-fake'])
        self.assertEqual(
            pack_install.record()['mason-fake']['source'], 'git+https://example.org/fake@v2'
        )
        self.assertEqual(
            sorted(p.name for p in paths.packs_home().iterdir()), ['installed.json', 'mason-fake']
        )

    def test_from_several_repositories(self) -> None:
        pack_install.install('git+https://example.org/one@v1', run=fake_uv())
        pack_install.install(
            'git+https://example.com/two@v3#subdirectory=packs/other',
            run=fake_uv('mason_fake_other', 'other'),
        )
        self.assertEqual(sorted(pack_install.record()), ['mason-fake', 'mason-fake-other'])
        self.assertEqual({'fake', 'other'}, {p.name for p in packs.installed().packs} & {
            'fake', 'other'})  # fmt: skip

    def test_sync_reinstalls_from_the_record(self) -> None:
        self.assertEqual(pack_install.sync(run=fake_uv()), 'no packs installed with mason pack\n')
        pack_install.install('./fake', run=fake_uv())
        shutil.rmtree(paths.packs_home() / 'mason-fake')
        self.assertIn('mason-fake: installed from ./fake', pack_install.sync(run=fake_uv()))
        self.assertTrue((paths.packs_home() / 'mason-fake').is_dir())

    def test_refusals(self) -> None:
        for run, said in (
            (failing_uv, 'uv could not install it:\nerror: no such repository'),
            (fake_uv(points=False), 'it declares no pack'),
            (fake_uv(extra='artifacts'), 'it installs mason itself'),
        ):
            with self.subTest(said=said), self.assertRaisesRegex(pack_install.PackError, said):
                pack_install.install('./somewhere', run=run)
        self.assertEqual(pack_install.record(), {})
        self.assertEqual(
            [p.name for p in paths.packs_home().iterdir()], []
        )  # nothing half-installed
        with self.assertRaisesRegex(pack_install.PackError, 'nothing: not installed'):
            pack_install.remove('nothing')

    def test_what_it_would_trust_is_shown_before_its_code_runs(self) -> None:
        shown = []

        def refuse(summary: str) -> bool:
            shown.append(summary)
            return False

        def with_a_dependency(source: str, target: Path) -> subprocess.CompletedProcess[str]:
            fake_uv()(source, target)
            (target / 'requests-2.32.3.dist-info').mkdir()
            return subprocess.CompletedProcess([], 0, '', '')

        said = pack_install.install('git+https://x/fake@v1', run=with_a_dependency, confirm=refuse)
        self.assertEqual(said, 'Nothing installed.\n')
        (summary,) = shown
        self.assertIn('mason-fake 0.1.0, from git+https://x/fake@v1', summary)
        self.assertIn('declares the pack fake', summary)
        self.assertIn('installs with it: requests 2.32.3', summary)
        self.assertNotIn('mason_fake', sys.modules)  # its code wasn't run to say so
        self.assertEqual(pack_install.record(), {})
        self.assertEqual([p.name for p in paths.packs_home().iterdir()], [])
        agreed = pack_install.install('./fake', run=fake_uv(), confirm=lambda summary: True)
        self.assertIn('installed from ./fake', agreed)

    def test_a_broken_record(self) -> None:
        paths.packs_home().mkdir(parents=True)
        (paths.packs_home() / pack_install.RECORD).write_text('{')
        with self.assertRaisesRegex(pack_install.PackError, 'is not valid JSON'):
            pack_install.record()


class LoadingTests(Clean):
    def test_a_pack_for_another_mason_is_not_loaded(self) -> None:
        pack_install.install('./old', run=fake_uv(requires='>=0.1,<0.2'))
        loaded = packs.installed()
        self.assertNotIn('fake', [p.name for p in loaded.packs])
        problem = dict(loaded.problems)['fake']
        self.assertIn('is for mason >=0.1,<0.2', problem)
        self.assertIn('not loaded', pack_install.listing())

    def test_one_installed_with_mason_pack_wins(self) -> None:
        pack_install.install('./newer', run=fake_uv('mason_fake', 'sentry'))
        sentry = next(p for p in packs.installed().packs if p.name == 'sentry')
        self.assertEqual(sentry.skills, ('fake-skill',))

    def test_after_mason_on_the_path(self) -> None:
        pack_install.install('./fake', run=fake_uv())
        packs.installed()
        directory = str(paths.packs_home() / 'mason-fake')
        self.assertIn(directory, sys.path)
        self.assertGreater(sys.path.index(directory), sys.path.index(self.engine()))

    def engine(self) -> str:
        import artifacts

        root = str(Path(artifacts.__file__).resolve().parent.parent)
        return next(p for p in sys.path if p and Path(p).resolve() == Path(root))


class CommandTests(Clean):
    def test_through_mason(self) -> None:
        from artifacts import cli

        out = io.StringIO()
        asked = io.StringIO()
        with (
            mock.patch.object(pack_install, '_uv', fake_uv()),
            mock.patch('builtins.input', return_value='n'),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(asked),
        ):
            self.assertEqual(cli.main(['pack', 'install', './fake']), 0)
        self.assertIn('Nothing installed.', out.getvalue())
        self.assertIn('mason-fake 0.1.0, from ./fake', asked.getvalue())
        self.assertIn("A pack's code runs inside mason with your access", asked.getvalue())
        self.assertFalse((paths.packs_home() / 'mason-fake').exists())
        with mock.patch.object(pack_install, '_uv', fake_uv()), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(['pack', 'install', './fake', '--yes']), 0)
        self.assertIn('mason-fake: installed', out.getvalue())
        self.assertEqual(json.loads((paths.packs_home() / 'installed.json').read_text())[
            'mason-fake']['packs'], ['fake'])  # fmt: skip
        self.assertEqual(cli.main(['pack', 'remove', 'nothing']), 1)


if __name__ == '__main__':
    unittest.main()
