import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from artifacts import doctor, inbox, paths, project, runner, skills, version

from . import HOME, ROOT
from .identity import give_all
from .test_projects import github_stand_in

SKILL = """---
name: {name}
description: 'Used when asked to "do it", or ''it'' for short.'
version: 1.2.0
metadata:
  mason-requires: '{requires}'
  mason-task: 'Do {name} for this project'
---

# {name}
"""


def install(directory: Path, name: str, requires: str = '>=0.1') -> Path:
    path = directory / name / 'SKILL.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    text = SKILL.format(name=name, requires=requires)
    if not requires:
        text = text.replace("  mason-requires: ''\n", '')
    path.write_text(text)
    return path


class FrontmatterTests(unittest.TestCase):
    def test_reads_scalars_and_the_metadata_map(self) -> None:
        data = skills.frontmatter(SKILL.format(name='x', requires='>=0.2,<0.3'))
        self.assertEqual(data['name'], 'x')
        self.assertEqual(data['description'], 'Used when asked to "do it", or \'it\' for short.')
        self.assertEqual(data['version'], '1.2.0')
        self.assertEqual(
            data['metadata'],
            {'mason-requires': '>=0.2,<0.3', 'mason-task': 'Do x for this project'},
        )

    def test_malformed(self) -> None:
        for text, message in (
            ('# no frontmatter\n', 'has no frontmatter'),
            ('---\nname: x\n', 'not closed'),
            ('---\nname x\n---\n', 'cannot read'),
            ('---\n  indented: x\n---\n', 'outside a map'),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(skills.SkillError, message):
                skills.frontmatter(text)

    def test_every_workflow_skill_states_a_range_this_mason_meets(self) -> None:
        engine = version.package_version()
        for name in (n for n in skills.workflows() if (ROOT / 'skills' / n).is_dir()):
            with self.subTest(skill=name):
                skill = skills.read(ROOT / 'skills' / name / 'SKILL.md')
                self.assertEqual(skill.name, name)
                self.assertIsNotNone(skill.version)
                self.assertIsNone(skill.problem(engine))

    def test_gh_takes_the_repository_and_mason_the_project(self) -> None:
        # A project's name in mason is not its GitHub repository (docs/design.md §8): gh is given
        # `--repo <repo.name>`, and mason's commands `--project`.
        for path in sorted((ROOT / 'skills').glob('*/SKILL.md')):
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                with self.subTest(skill=path.parent.name, line=number):
                    if re.search(r'\bgh (issue|pr|api|label|repo)\b', line):
                        self.assertNotIn('--project', line)
                    if re.search(r'\bmason (publish|results|note)\b', line):
                        self.assertNotIn('--repo', line)


class SessionCommandTests(unittest.TestCase):
    def test_masons_skills_run_only_what_a_session_may(self) -> None:
        # An unattended session runs only mason's commands for a run, and its pack's: mason's own
        # skills have no pack, so they use only the first (runner.mason_tools).
        for path in sorted((ROOT / 'skills').glob('*/SKILL.md')):
            text = path.read_text(encoding='utf-8')
            for block in re.findall(r'^```sh\n(.*?)^```$', text, re.DOTALL | re.MULTILINE):
                for line in block.splitlines():
                    if not line.strip().startswith('mason '):
                        continue
                    with self.subTest(skill=path.parent.name, line=line):
                        self.assertTrue(
                            any(
                                line.strip().startswith(f'mason {name} ')
                                for name in runner.SESSION_COMMANDS
                            ),
                            line,
                        )


class DeclarationTests(unittest.TestCase):
    def declare(self, **metadata: str) -> skills.Skill:
        lines = ''.join(f"  {k.replace('_', '-')}: '{v}'\n" for k, v in metadata.items())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'x' / 'SKILL.md'
            path.parent.mkdir()
            path.write_text(f'---\nname: x\nmetadata:\n{lines}---\n')
            return skills.read(path)

    def test_a_workflow(self) -> None:
        skill = self.declare(
            mason_task='Review #{pr}',
            mason_inputs='pr',
            mason_tools='Bash(make *), Bash(npm *)',
            mason_env='A_TOKEN',
            mason_github='alerts, discussions',
        )
        expected = skills.Workflow(
            'Review #{pr}',
            ('Bash(make *)', 'Bash(npm *)'),
            True,
            ('A_TOKEN',),
            ('alerts', 'discussions'),
        )
        self.assertEqual(skill.workflow, expected)
        self.assertIsNone(self.declare(mason_requires='>=0.1').workflow)

    def test_what_it_reads(self) -> None:
        skill = self.declare(
            mason_task='Report',
            mason_reads='dependency-assessment, sentry-errors',
            mason_acts_on='sentry-errors: code_fix',
            mason_consumes='weekly-report',
        )
        self.assertEqual(
            skill.workflow.reads, ('sentry-errors', 'weekly-report', 'dependency-assessment')
        )
        self.assertEqual(self.declare(mason_task='Do').workflow.reads, ())

    def test_malformed(self) -> None:
        for metadata, message in (
            ({'mason_task': 'Review #{pr}'}, 'exactly when'),
            ({'mason_task': 'Review', 'mason_inputs': 'pr'}, 'exactly when'),
            ({'mason_task': 'Do', 'mason_inputs': 'month'}, 'unknown month'),
            ({'mason_task': 'Do', 'mason_github': 'issues'}, 'unknown issues'),
            ({'mason_task': 'Do', 'mason_reads': 'Not A Workflow'}, 'mason-reads'),
        ):
            with (
                self.subTest(metadata=metadata),
                self.assertRaisesRegex(skills.SkillError, message),
            ):
                self.declare(**metadata)

    def test_the_checkout_comes_after_what_is_installed(self) -> None:
        env = dict(os.environ, MASON_SKILLS_PATH=f'/a{os.pathsep}/b')
        self.assertEqual(skills.directories(env)[-2:], [Path('/a'), Path('/b')])
        self.assertIn('code-review', skills.workflows())  # this checkout's, in the tests
        with self.assertRaisesRegex(ValueError, 'nope is not an installed workflow'):
            runner.declared('nope')


class RequirementTests(unittest.TestCase):
    def test_satisfies(self) -> None:
        self.assertTrue(skills.satisfies('0.2.0', '>=0.2,<0.3'))
        self.assertTrue(skills.satisfies('0.2.9', '>=0.2, <0.3'))
        self.assertFalse(skills.satisfies('0.3.0', '>=0.2,<0.3'))
        self.assertFalse(skills.satisfies('0.1.9', '>=0.2'))
        # main carries the next release as a development version, so packs can track it.
        self.assertTrue(skills.satisfies('0.10.0.dev0', '>=0.10,<2'))
        self.assertFalse(skills.satisfies('0.10.0.dev0', '>=0.11'))
        self.assertTrue(skills.satisfies('1.0', '==1.0.0'))
        self.assertTrue(skills.satisfies('0.2.0.dev1', '>0.1'))

    def test_malformed(self) -> None:
        for engine, requirement in (('0.2', '~=0.2'), ('0.2', '>=x'), ('dev', '>=0.1')):
            with self.subTest(requirement=requirement), self.assertRaises(skills.SkillError):
                skills.satisfies(engine, requirement)

    def test_problems(self) -> None:
        skill = skills.Skill('x', Path('/s/x/SKILL.md'), '1.0', '>=0.3')
        self.assertIn('needs mason >=0.3, and this is mason 0.2.0', skill.problem('0.2.0'))
        self.assertIn('install the skill again', skill.problem('0.2.0'))
        self.assertIsNone(skill.problem('unknown'))  # a checkout that isn't installed
        unstated = skills.Skill('x', Path('/s/x/SKILL.md'), '1.0', None)
        self.assertIn('states no mason-requires', unstated.problem('0.2.0'))


class WithoutTheCheckout(unittest.TestCase):
    """Only what a test installs: not this checkout's skills (MASON_SKILLS_PATH)."""

    def setUp(self) -> None:
        self._path = os.environ.pop('MASON_SKILLS_PATH', None)
        give_all()

    def tearDown(self) -> None:
        if self._path is not None:
            os.environ['MASON_SKILLS_PATH'] = self._path


class InstalledTests(WithoutTheCheckout):
    def tearDown(self) -> None:
        super().tearDown()
        shutil.rmtree(paths.data_home(), ignore_errors=True)
        shutil.rmtree(HOME / '.claude', ignore_errors=True)

    def test_masons_own_copy_is_found_first(self) -> None:
        mine, everywhere = skills.directories()[0], skills.directories()[2]
        self.assertEqual(everywhere, HOME / '.claude' / 'skills')
        install(everywhere, 'code-review', '>=9')
        other = everywhere / 'not-a-workflow' / 'SKILL.md'
        other.parent.mkdir()
        other.write_text('---\nname: not-a-workflow\ndescription: >\n  folded: text\n---\n')
        (everywhere / 'notes' / 'SKILL.md').parent.mkdir()
        (everywhere / 'notes' / 'SKILL.md').write_text('---\nname: notes\n---\n')
        self.assertEqual([s.name for s in skills.installed()], ['code-review'])
        with self.assertRaisesRegex(skills.SkillError, 'needs mason >=9'):
            skills.check('code-review')
        install(mine, 'code-review')
        self.assertEqual(skills.find('code-review').path.parent.parent, mine)
        self.assertEqual(skills.check('code-review').version, '1.2.0')
        self.assertIsNone(skills.check('sentry-errors'))  # not installed: nothing to check

    def test_doctor_reports_each_skill(self) -> None:
        self.assertEqual(doctor.check_skills([], '0.2.0')[0].status, doctor.WARN)
        install(skills.directories()[0], 'code-review')
        install(skills.directories()[0], 'sentry-errors', '>=9')
        checks = doctor.check_skills(skills.installed(), '0.2.0', 'dependency-report')
        by_name = {c.name: c for c in checks}
        self.assertEqual(by_name['skill code-review'].status, doctor.OK)
        self.assertIn('1.2.0, in', by_name['skill code-review'].detail)
        self.assertEqual(by_name['skill sentry-errors'].status, doctor.FAIL)
        self.assertEqual(by_name['skill dependency-report'].detail, 'not installed')

    def test_a_workflow_skill_that_cant_be_read_is_reported_not_fatal(self) -> None:
        # Such as one from an earlier release, left beside this mason after an upgrade.
        mine = skills.directories()[0]
        install(mine, 'code-review')
        old = install(mine, 'upgrades')
        old.write_text(
            old.read_text().replace(
                '  mason-task:', "  mason-acts-on: 'x: dependency'\n  mason-task:"
            )
        )
        self.assertEqual([s.name for s in skills.installed()], ['code-review'])
        ((path, problem),) = skills.unreadable()
        self.assertEqual(path, old)
        self.assertIn('dependency is not a finding kind', problem)
        checks = {c.name: c for c in doctor.check_skills(
            skills.installed(), '0.2.0', unreadable=skills.unreadable())}  # fmt: skip
        self.assertEqual(checks['skill upgrades'].status, doctor.FAIL)
        self.assertEqual(checks['skill code-review'].status, doctor.OK)
        with self.assertRaisesRegex(skills.SkillError, 'upgrades/SKILL.md: mason-acts-on'):
            skills.resolve('upgrades')
        self.assertIsNone(skills.resolve('missing'))


class CliTests(WithoutTheCheckout):
    def setUp(self) -> None:
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)
        subprocess.run(['git', 'init', '-q', str(self.project)], check=True)
        git = ['git', '-C', str(self.project)]
        subprocess.run([*git, 'remote', 'add', 'origin', 'git@github.com:o/app.git'], check=True)
        # run-start needs the main branch, from origin/HEAD.
        subprocess.run(
            [*git, 'symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main'],
            check=True,
        )

    def tearDown(self) -> None:
        super().tearDown()
        self._tmp.cleanup()
        for home in (paths.data_home(), paths.state_home()):
            shutil.rmtree(home, ignore_errors=True)

    def mason(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_run_refuses_a_skill_for_another_mason(self) -> None:
        install(skills.directories()[0], 'dependency-report', '>=9')
        result = self.mason('run', 'dependency-report', '--project', str(self.project), '--dry-run')
        self.assertEqual(result.returncode, 1)
        self.assertIn('needs mason >=9', result.stderr)
        self.assertIn('dependency-report not started', result.stderr)

    def test_run_start_records_the_versions(self) -> None:
        install(skills.directories()[0], 'dependency-report')
        result = self.mason('run-start', str(self.project), 'dependency-report')
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads((Path(json.loads(result.stdout)['dir']) / 'run.json').read_text())
        self.assertEqual(record['produced_by']['skill_version'], '1.2.0')
        self.assertEqual(record['produced_by']['mason_version'], version.package_version())
        self.assertEqual(record['produced_by']['skill_source'], 'installed')


class ProjectSkillTests(WithoutTheCheckout):
    """A project's settings can map a workflow to a skill elsewhere; a run stages its skills."""

    def setUp(self) -> None:
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.installed = skills.directories()[0]

    def tearDown(self) -> None:
        super().tearDown()
        self._tmp.cleanup()
        shutil.rmtree(paths.data_home(), ignore_errors=True)
        shutil.rmtree(paths.config_home(), ignore_errors=True)
        shutil.rmtree(paths.state_home(), ignore_errors=True)

    def test_mapped_over_installed(self) -> None:
        install(self.installed, 'code-review')
        mine = install(self.tmp / 'team', 'code-review').parent
        self.assertEqual(skills.resolve('code-review').path.parent.parent, self.installed)
        self.assertEqual(
            skills.resolve('code-review', {'code-review': str(mine)}).path.parent, mine
        )
        mapping = {'code-review': str(mine / 'SKILL.md')}
        self.assertEqual(skills.resolve('code-review', mapping).path.parent, mine)
        self.assertIsNone(skills.resolve('sentry-errors'))

    def test_bad_mappings(self) -> None:
        install(self.installed, 'code-review')
        other = install(self.tmp, 'dependency-report').parent
        for mapping, message in (
            ({'code-review': str(self.tmp / 'missing')}, 'no SKILL.md'),
            ({'code-review': str(other)}, 'is the dependency-report skill'),
        ):
            with self.subTest(mapping=mapping), self.assertRaisesRegex(skills.SkillError, message):
                skills.resolve('code-review', mapping)
        plain = self.tmp / 'plain' / 'code-review' / 'SKILL.md'
        plain.parent.mkdir(parents=True)
        plain.write_text('---\nname: code-review\n---\n')
        with self.assertRaisesRegex(skills.SkillError, 'declares no mason-task'):
            skills.resolve('code-review', {'code-review': str(plain.parent)})

    def test_stage_links_the_skill_and_those_it_names(self) -> None:
        upgrades = install(self.installed, 'dependency-upgrades')
        upgrades.write_text(upgrades.read_text() + '\nRead ../dependency-assessment/SKILL.md.\n')
        mine = install(self.tmp / 'team', 'dependency-assessment').parent
        install(self.installed, 'code-review')
        session = self.tmp / 'session'
        skill_file = skills.stage(
            'dependency-upgrades', session, {'dependency-assessment': str(mine)}
        )
        staged = session / '.claude' / 'skills'
        self.assertEqual(skill_file, staged / 'dependency-upgrades' / 'SKILL.md')
        self.assertEqual(
            sorted(p.name for p in staged.iterdir()),
            ['dependency-assessment', 'dependency-upgrades'],
        )
        self.assertEqual((staged / 'dependency-assessment').resolve(), mine.resolve())
        self.assertTrue(skill_file.is_file())

    def test_stage_needs_every_skill_named(self) -> None:
        upgrades = install(self.installed, 'dependency-upgrades')
        upgrades.write_text(upgrades.read_text() + '\nRead ../dependency-assessment/SKILL.md.\n')
        with self.assertRaisesRegex(skills.SkillError, 'dependency-assessment is not installed'):
            skills.stage('dependency-upgrades', self.tmp / 'session')

    def test_settings(self) -> None:
        self.assertEqual(project.check({'skills': {'code-review': '~/team/code-review'}}), [])
        self.assertTrue(project.check({'skills': {'code-review': 3}}))
        self.assertTrue(project.check({'skills': 'code-review'}))
        path = paths.settings('o/app')
        path.parent.mkdir(parents=True)
        path.write_text("version = 2\n[skills]\ncode-review = '~/team/code-review'\n")
        self.assertEqual(project.skill_paths('o/app'), {'code-review': '~/team/code-review'})

    def test_a_mapped_workflow_brings_its_settings(self) -> None:
        mine = install(self.tmp / 'team', 'billing-reconcile').parent
        (mine / 'settings.toml').write_text(
            "[period_days]\ntype = 'int'\nrequired = true\ndefault = 7\n"
        )
        project_dir = self.tmp / 'app'
        subprocess.run(['git', 'init', '-q', str(project_dir)], check=True)
        git = ['git', '-C', str(project_dir)]
        subprocess.run([*git, 'remote', 'add', 'origin', 'git@github.com:o/app.git'], check=True)
        path = paths.settings('o/app')
        path.parent.mkdir(parents=True)
        path.write_text(f"version = 2\n[skills]\nbilling-reconcile = '{mine}'\n")
        resolved = project.resolve(project_dir)
        self.assertEqual(resolved.config['billing-reconcile'], {'period_days': 7})
        path.write_text(path.read_text() + "[billing-reconcile]\nperiod_days = 'x'\n")
        with self.assertRaisesRegex(project.ConfigError, 'period_days: must be an integer'):
            project.resolve(project_dir)

    def test_run_uses_the_mapped_skill(self) -> None:
        install(self.installed, 'code-review')
        mine = install(self.tmp / 'team', 'code-review').parent
        task = mine / 'SKILL.md'
        task.write_text(
            task.read_text()
            .replace('Do code-review for this project', 'Team review #{pr}')
            .replace('  mason-task', "  mason-inputs: 'pr'\n  mason-task")
        )
        path = paths.settings('o/app')
        path.parent.mkdir(parents=True)
        path.write_text(f"version = 2\n[skills]\ncode-review = '{mine}'\n")
        project_dir = self.tmp / 'app'
        subprocess.run(['git', 'init', '-q', str(project_dir)], check=True)
        git = ['git', '-C', str(project_dir)]
        subprocess.run([*git, 'remote', 'add', 'origin', 'git@github.com:o/app.git'], check=True)
        # mason fetches the PR's head before the session, from a stand-in for GitHub.
        env = dict(os.environ, **github_stand_in(self.tmp / 'github'))
        bare = self.tmp / 'github' / 'remote' / 'o/app.git'
        subprocess.run(
            ['git', '-C', str(bare), 'update-ref', 'refs/pull/9/head', 'HEAD'], check=True
        )
        result = subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), 'run', 'code-review',
             '--project', str(project_dir), '--pr', '9', '--claude', 'true'],
            capture_output=True, text=True, check=False, env=env,
        )  # fmt: skip
        self.assertIn('fetched pull request #9', result.stderr)
        self.assertEqual(result.returncode, 0, result.stderr)
        (session,) = (paths.project_state('o/app') / 'sessions').iterdir()
        self.assertEqual((session / '.claude' / 'skills' / 'code-review').resolve(), mine.resolve())


class SettingsTests(unittest.TestCase):
    def test_a_secret_setting(self) -> None:
        settings = skills.parse_settings(
            "[token]\ntype = 'secret'\ndefault = 'cmd:secret-tool lookup service acme'\n"
        )
        self.assertEqual(settings.keys['token'].kind, 'secret')
        with self.assertRaisesRegex(skills.SkillError, 'token: its default is not a secret$'):
            skills.parse_settings("[token]\ntype = 'secret'\ndefault = 'acme-token'\n")

    def test_every_workflow_skill_declares_readable_settings(self) -> None:
        for path in sorted((ROOT / 'skills').glob('*/settings.toml')):
            with self.subTest(skill=path.parent.name):
                settings = skills.parse_settings(path.read_text())
                self.assertTrue(settings.keys)
                for setting in settings.keys.values():
                    if setting.detect:
                        self.assertIn(setting.detect, project.DETECTORS)

    def test_the_pack_guides_example_is_read_as_written(self) -> None:
        text = (ROOT / 'docs' / 'packs.md').read_text(encoding='utf-8')
        block = re.search(r'### 7.1 Settings.*?```toml\n(.*?)```', text, re.S)
        settings = skills.parse_settings(block.group(1))
        self.assertEqual(sorted(settings.keys), ['globs', 'paths', 'publish', 'style'])
        self.assertEqual(settings.keys['paths'].detect, 'todos.source_dirs')

    def test_a_detector_is_the_engines_or_a_packs(self) -> None:
        for name in ('conventions', 'dependabot.pip_requirements', 'code-review.rules'):
            text = f"[x]\ntype = 'list'\ndetect = '{name}'\n"
            self.assertEqual(skills.parse_settings(text).keys['x'].detect, name)
        for bad in ("'Pip'", "'a.b.c'", "'.x'", '3'):
            with self.subTest(bad=bad), self.assertRaisesRegex(skills.SkillError, 'x: detect'):
                skills.parse_settings(f"[x]\ntype = 'list'\ndetect = {bad}\n")

    def test_doctor_warns_of_a_detector_no_pack_provides(self) -> None:
        checks = {
            c.name: c
            for c in doctor.check_skills(
                skills.installed(), version.package_version(), detectors=project.detectors()
            )
        }
        self.assertEqual(checks['skill example-report'].status, doctor.OK)
        upgrades = checks['skill dependency-upgrades']
        self.assertEqual(upgrades.status, doctor.WARN)
        self.assertIn('dependabot.npm_build, dependabot.npm_projects', upgrades.detail)

    def test_a_declaration(self) -> None:
        settings = skills.parse_settings(
            "one_of = ['a', 'b']\none_of_hint = 'nothing'\n"
            "[a]\ntype = 'list'\nrequired = true\ndefault = []\ndetect = 'conventions'\n"
            "[b]\ntype = 'str'\nchoices = ['x', 'y']\nrequired_with = 'a'\n"
        )
        self.assertEqual(settings.one_of, ('a', 'b'))
        self.assertEqual(settings.keys['a'], skills.Setting('list', True, [], 'conventions'))
        self.assertEqual(settings.keys['b'].choices, ('x', 'y'))

    def test_malformed(self) -> None:
        for text, message in (
            ('[a\n', 'not valid TOML'),
            ('a = 1\n', 'must be a table'),
            ("[a]\ntype = 'list'\nhelp = 'x'\n", 'unknown help'),
            ("[a]\ntype = 'float'\n", 'type must be one of'),
            ("[a]\ntype = 'int'\ndefault = 0\n", 'is not a int'),
            ("[a]\ntype = 'list'\ndefault = [1]\n", 'is not a list'),
            ("[a]\ntype = 'list'\nchoices = ['x']\n", 'choices are for a str key'),
            ("[a]\ntype = 'str'\nrequired_with = 'b'\n", "names no key 'b'"),
            ("one_of = ['b']\n[a]\ntype = 'str'\n", 'one_of names no key b'),
            ("one_of = 'a'\n[a]\ntype = 'str'\n", 'must be a list'),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(skills.SkillError, message):
                skills.parse_settings(text)


class GrantTests(WithoutTheCheckout):
    """A mapped skill's tools need the developer's grant before an unattended run uses them."""

    def setUp(self) -> None:
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.mine = install(self.tmp / 'team', 'code-review').parent
        text = (self.mine / 'SKILL.md').read_text()
        (self.mine / 'SKILL.md').write_text(
            text.replace(
                '  mason-task', "  mason-tools: 'Bash(make *), Bash(gh pr merge *)'\n  mason-task"
            )
        )
        self.project = self.tmp / 'app'
        subprocess.run(['git', 'init', '-q', str(self.project)], check=True)
        git = ['git', '-C', str(self.project)]
        subprocess.run([*git, 'remote', 'add', 'origin', 'git@github.com:o/app.git'], check=True)

    def tearDown(self) -> None:
        super().tearDown()
        self._tmp.cleanup()
        for home in (paths.data_home(), paths.config_home(), paths.state_home()):
            shutil.rmtree(home, ignore_errors=True)

    def settings(self, extra: str = '') -> None:
        path = paths.settings('o/app')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"version = 2\n[skills]\ncode-review = '{self.mine}'\n{extra}")

    def run_unattended(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), 'run', 'code-review',
             '--project', str(self.project), '--unattended', '--dry-run'],
            capture_output=True, text=True, check=False,
        )  # fmt: skip

    def test_ungranted(self) -> None:
        spec = skills.read(self.mine / 'SKILL.md').workflow
        mapping = {'code-review': str(self.mine)}
        self.assertEqual(runner.ungranted('code-review', spec, {}, {}), [])  # installed: trusted
        self.assertEqual(
            runner.ungranted('code-review', spec, mapping, {}),
            ['Bash(make *)', 'Bash(gh pr merge *)'],
        )
        granted = {'code-review': ['Bash(make *)']}
        self.assertEqual(
            runner.ungranted('code-review', spec, mapping, granted), ['Bash(gh pr merge *)']
        )

    def test_an_unattended_run_waits_for_the_grant(self) -> None:
        self.settings()
        result = self.run_unattended()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "haven't granted for unattended runs: 'Bash(make *)', 'Bash(gh pr merge *)'",
            result.stderr,
        )
        self.assertIn(
            "[grants]\ncode-review = ['Bash(make *)', 'Bash(gh pr merge *)']", result.stderr
        )

    def test_granted_tools_are_allowed_and_denied_ones_still_refused(self) -> None:
        self.settings("[grants]\ncode-review = ['Bash(make *)', 'Bash(gh pr merge *)']\n")
        result = self.run_unattended()
        self.assertEqual(result.returncode, 0, result.stderr)
        allowed, denied = result.stdout.split('--disallowedTools')
        self.assertIn("'Bash(make *)'", allowed)
        # A session never reaches GitHub itself: a grant can't make it.
        self.assertIn("'Bash(gh *)'", denied)

    def test_interactive_runs_need_no_grant(self) -> None:
        self.settings()
        result = subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), 'run', 'code-review',
             '--project', str(self.project), '--dry-run'],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_settings_and_inbox(self) -> None:
        self.assertTrue(project.check({'grants': {'code-review': 'Bash(make *)'}}))
        self.settings("[workflows]\nenabled = ['code-review']\n")
        items = inbox.local_items('o/app', ['code-review'], dict(os.environ))
        self.assertEqual(
            [i.text for i in items],
            ['code-review: unattended runs are refused until you grant its mapped skill '
             'Bash(make *), Bash(gh pr merge *)'],
        )  # fmt: skip
        self.settings("[grants]\ncode-review = ['Bash(make *)', 'Bash(gh pr merge *)']\n")
        self.assertEqual(
            project.grants('o/app'), {'code-review': ['Bash(make *)', 'Bash(gh pr merge *)']}
        )
        self.assertEqual(inbox.local_items('o/app', ['code-review'], dict(os.environ)), [])


class ProvenanceTests(WithoutTheCheckout):
    def setUp(self) -> None:
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        super().tearDown()
        self._tmp.cleanup()
        shutil.rmtree(paths.data_home(), ignore_errors=True)
        shutil.rmtree(HOME / '.claude', ignore_errors=True)

    def test_where_an_unmapped_skill_was_found(self) -> None:
        dirs = skills.directories(dict(os.environ, MASON_SKILLS_PATH=str(self.tmp)))
        for directory, expected in (
            (dirs[0], 'installed'),
            (dirs[2], 'global'),
            (self.tmp, 'path'),
        ):
            with self.subTest(expected=expected):
                skill = skills.read(install(directory, 'code-review'))
                env = dict(os.environ, MASON_SKILLS_PATH=str(self.tmp))
                self.assertEqual(skills.provenance('code-review', skill, {}, env), expected)

    def test_a_mapped_skill_names_its_repository_and_commit(self) -> None:
        repo = self.tmp / 'team'
        path = install(repo, 'code-review')
        mapping = {'code-review': str(path.parent)}
        skill = skills.read(path)
        self.assertEqual(skills.provenance('code-review', skill, mapping), 'mapped')  # not git
        git = ['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@example.com']
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run([*git, 'add', '.'], check=True)
        subprocess.run([*git, 'commit', '-q', '-m', 'x'], check=True)
        sha = subprocess.run(
            [*git, 'rev-parse', '--short=12', 'HEAD'], capture_output=True, text=True
        ).stdout.strip()
        self.assertEqual(
            skills.provenance('code-review', skill, mapping), f'mapped: a local repository@{sha}'
        )
        subprocess.run(
            [*git, 'remote', 'add', 'origin', 'https://user:t0ken@github.com/acme/skills.git'],
            check=True,
        )
        self.assertEqual(
            skills.provenance('code-review', skill, mapping),
            f'mapped: https://github.com/acme/skills.git@{sha}',
        )
        path.write_text(path.read_text() + 'changed\n')
        self.assertTrue(skills.provenance('code-review', skill, mapping).endswith('-dirty'))

    def test_published_with_the_run(self) -> None:
        from artifacts import render

        from .fixtures import CHANGE, FINDING, RUN, make

        produced_by = {**RUN['produced_by'], 'skill_version': '1.0', 'skill_source': 'mapped'}
        body = render.change_body(CHANGE, [FINDING], make(RUN, produced_by=produced_by))
        self.assertIn('dependency-upgrades 1.0 (mapped), mason', body)
        produced_by['skill_source'] = 'installed'
        body = render.change_body(CHANGE, [FINDING], make(RUN, produced_by=produced_by))
        self.assertIn('dependency-upgrades 1.0, mason', body)


if __name__ == '__main__':
    unittest.main()
