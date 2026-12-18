import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from collections.abc import Sequence
from pathlib import Path

from artifacts import paths, project, projects, skills, workspace

from . import ROOT
from .identity import give_all

REPO = 'o/app'


def make_clone(repo: str, directory: Path) -> str:
    """What `gh repo clone` leaves: a repository with an origin remote and origin/HEAD."""
    if (directory / '.git').exists():
        return f'fetched {repo}'
    git = ['git', '-C', str(directory), '-c', 'user.name=t', '-c', 'user.email=t@example.com']
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(directory)], check=True)
    subprocess.run([*git, 'remote', 'add', 'origin', f'git@github.com:{repo}.git'], check=True)
    (directory / 'README.md').write_text('# App\n')
    subprocess.run([*git, 'add', '.'], check=True)
    subprocess.run([*git, 'commit', '-q', '-m', 'base'], check=True)
    subprocess.run([*git, 'update-ref', 'refs/remotes/origin/main', 'HEAD'], check=True)
    subprocess.run(
        [*git, 'symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main'], check=True
    )
    return f'cloned {repo}'


def github_stand_in(directory: Path, repos: Sequence[str] = (REPO,)) -> dict[str, str]:
    """Variables that make git reach a local bare repository for each of `repos` where it would
    reach GitHub (`url.<local>.insteadOf`), so cloning and fetching run without a network."""
    lines = []
    for repo in repos:
        work, bare = directory / 'work' / repo, directory / 'remote' / f'{repo}.git'
        make_clone(repo, work)
        subprocess.run(['git', 'clone', '-q', '--bare', str(work), str(bare)], check=True)
        lines.append(f'[url "{bare.as_uri()}"]\n\tinsteadOf = https://github.com/{repo}.git\n')
    config = directory / 'gitconfig'
    config.write_text(''.join(lines), encoding='utf-8')
    return {'GIT_CONFIG_GLOBAL': str(config), 'GIT_CONFIG_NOSYSTEM': '1'}


class FakeGh:
    """gh, answering the calls `project add` makes."""

    def __init__(
        self,
        push: bool = True,
        discussions: bool = True,
        alerts: bool = True,
        label: bool = False,
        label_create_fails: bool = False,
    ) -> None:
        self.push, self.discussions, self.alerts, self.label = push, discussions, alerts, label
        self.label_create_fails = label_create_fails
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> tuple[int, str, str]:
        args = list(args)
        self.calls.append(args)
        if args[:2] == ['api', f'repos/{REPO}']:
            data = {'permissions': {'push': self.push}, 'has_discussions': self.discussions}
            return 0, json.dumps(data), ''
        if args[0] == 'api' and 'dependabot/alerts' in args[1]:
            return (0, '[]', '') if self.alerts else (1, '', 'HTTP 403: Resource not accessible\n')
        if args[:2] == ['label', 'list']:
            return 0, 'automation\n' if self.label else '', ''
        if args[:2] == ['label', 'create']:
            return (1, '', 'HTTP 403') if self.label_create_fails else (0, '', '')
        raise AssertionError(f'unexpected gh call: {args}')


class ChooseTests(unittest.TestCase):
    def test_everything_by_default(self) -> None:
        self.assertEqual(projects.choose(''), sorted(skills.workflows()))
        self.assertEqual(projects.choose(' all '), sorted(skills.workflows()))

    def test_names_and_numbers(self) -> None:
        first = sorted(skills.workflows())[0]
        self.assertEqual(
            projects.choose(f'1, dependency-report {first}'), [first, 'dependency-report']
        )
        self.assertIn(f'  1. {first}', projects.menu())

    def test_unknown(self) -> None:
        for text in ('nope', '0', str(len(skills.workflows()) + 1), 'all code-review'):
            with self.subTest(text=text), self.assertRaisesRegex(projects.ProjectError, 'known'):
                projects.choose(text)


class AccessTests(unittest.TestCase):
    def test_reads_permissions_alerts_and_the_label(self) -> None:
        access = projects.check_access(REPO, FakeGh(label=True))
        self.assertEqual(access, projects.Access(True, True, None, True))

    def test_problems_name_the_workflows_affected(self) -> None:
        access = projects.check_access(REPO, FakeGh(push=False, discussions=False, alerts=False))
        self.assertFalse(access.write)
        self.assertEqual(access.alerts_problem, 'HTTP 403: Resource not accessible')
        problems = access.problems(['dependency-report', 'code-review'])
        self.assertEqual(len(problems), 4)
        self.assertIn(
            'can only read this repository, and dependency-report, code-review push', problems[0]
        )
        self.assertIn("label doesn't exist, and this login can't create it", problems[1])
        self.assertIn('which dependency-report need', problems[2])
        self.assertIn('Discussions are turned off', problems[3])

    def test_a_workflow_that_publishes_nothing_only_reads(self) -> None:
        access = projects.Access(False, False, 'disabled', False)
        self.assertFalse(skills.workflows()['example-investigation'].publishes)
        self.assertTrue(skills.workflows()['skill-changes'].publishes)
        self.assertEqual(access.problems(['example-investigation']), [])
        problems = access.problems(['example-investigation', 'code-review'])
        self.assertIn('and code-review push', problems[0])
        self.assertNotIn('example-investigation', ' '.join(problems))

    def test_only_what_the_chosen_workflows_need(self) -> None:
        access = projects.Access(True, False, 'disabled', False)
        self.assertEqual(access.problems(['code-review']), [])

    def test_a_repository_gh_cannot_see(self) -> None:
        with self.assertRaisesRegex(projects.ProjectError, 'Not Found'):
            projects.check_access(REPO, lambda args: (1, '', 'HTTP 404: Not Found'))


class PlanTests(unittest.TestCase):
    def setUp(self) -> None:
        give_all()

    def tearDown(self) -> None:
        shutil.rmtree(paths.config_home(), ignore_errors=True)
        shutil.rmtree(paths.cache_home(), ignore_errors=True)

    def plan(self, workflows: list[str], gh: FakeGh | None = None, env: dict | None = None):
        return projects.plan(
            REPO, workflows, gh or FakeGh(), env=dict(os.environ, **(env or {})), clone=make_clone
        )

    def test_plan_then_apply(self) -> None:
        gh = FakeGh()
        plan = self.plan(['example-report', 'code-review'], gh)
        self.assertEqual(plan.clone, paths.clone(REPO))
        self.assertTrue(plan.create_label)
        self.assertEqual((plan.access_problems, plan.missing, plan.packs_wanting), ([], {}, []))
        self.assertFalse(plan.settings.exists())  # planning writes nothing
        settings = tomllib.loads(plan.settings_text)
        self.assertEqual(settings['workflows'], {'enabled': ['example-report', 'code-review']})
        self.assertIn('added = ', plan.settings_text)
        self.assertEqual(settings['repo'], {})  # detected values are commented out, not pinned
        self.assertIn('# name = "o/app"', plan.settings_text)
        self.assertNotIn('[sentry-errors]', plan.settings_text)  # only what these workflows read

        self.assertIn('created the `automation` label', projects.apply(plan, gh))
        self.assertEqual(gh.calls[-1][:3], ['label', 'create', 'automation'])
        self.assertEqual(project.enabled_workflows(REPO), ['example-report', 'code-review'])

    def test_settings_still_needed(self) -> None:
        plan = self.plan(['sentry-errors'], env={'SENTRY_AUTH_TOKEN': ''})
        self.assertIn('sentry_org', plan.missing['sentry-errors'])
        self.assertIn('Settings still to add', plan.describe())
        self.assertNotIn('SENTRY_AUTH_TOKEN', plan.describe())  # tokens are the pack's

    def test_what_the_packs_need(self) -> None:
        def locked(repo: str, directory: Path) -> str:
            said = make_clone(repo, directory)
            (directory / 'EXAMPLE_LOCKED').touch()
            return said

        plan = projects.plan(REPO, ['example-report'], FakeGh(), env=dict(os.environ), clone=locked)
        self.assertEqual(
            plan.packs_wanting,
            [
                (
                    'example',
                    'fail',
                    f'no login to the example service for {REPO}: `example login` first',
                )
            ],
        )
        self.assertIn(
            'What the packs need before their workflows run:\n- example (fail)', plan.describe()
        )

    def test_existing_label_and_read_only_login(self) -> None:
        plan = self.plan(['dependency-assessment'], FakeGh(label=True))
        self.assertFalse(plan.create_label)
        plan = self.plan(['dependency-assessment'], FakeGh(push=False))
        self.assertFalse(plan.create_label)  # it couldn't
        self.assertTrue(plan.access_problems)
        done = projects.apply(plan, FakeGh(push=False))
        self.assertIn("Didn't create the `automation` label: the GitHub login can only read", done)
        self.assertIn('mason doctor --project o/app', done)

    def test_a_read_only_login_is_enough_for_a_workflow_that_publishes_nothing(self) -> None:
        plan = self.plan(['example-investigation'], FakeGh(push=False))
        self.assertEqual(plan.access_problems, [])
        self.assertTrue(plan.label_missing)
        self.assertIn("Didn't create", projects.apply(plan, FakeGh(push=False)))

    def test_an_added_project_is_refused(self) -> None:
        plan = self.plan(['code-review'])
        projects.apply(plan, FakeGh())
        with self.assertRaisesRegex(projects.ProjectError, 'already added'):
            self.plan(['code-review'])

    def test_bad_names_and_failed_clones(self) -> None:
        with self.assertRaisesRegex(projects.ProjectError, 'owner/name'):
            projects.plan('not-a-repo', ['code-review'], FakeGh(), clone=make_clone)

        def fail(repo: str, directory: Path) -> str:
            raise workspace.WorkspaceError('gh repo clone failed: not found')

        with self.assertRaisesRegex(projects.ProjectError, 'not found'):
            projects.plan(REPO, ['code-review'], FakeGh(), clone=fail)

    def test_label_failure_writes_nothing(self) -> None:
        plan = self.plan(['code-review'])
        with self.assertRaisesRegex(projects.ProjectError, 'label create failed'):
            projects.apply(plan, FakeGh(label_create_fails=True))
        self.assertFalse(plan.settings.exists())


class EnabledSettingTests(unittest.TestCase):
    def tearDown(self) -> None:
        shutil.rmtree(paths.config_home(), ignore_errors=True)

    def test_names_are_only_type_checked(self) -> None:
        # An uninstalled workflow must not make the settings file unreadable.
        self.assertEqual(project.check({'workflows': {'enabled': ['code-review', 'deploy']}}), [])
        self.assertIn('must be an array', project.check({'workflows': {'enabled': 'all'}})[0])

    def test_every_workflow_unless_the_settings_say(self) -> None:
        self.assertEqual(project.enabled_workflows(REPO), sorted(skills.workflows()))
        path = paths.settings(REPO)
        path.parent.mkdir(parents=True)
        path.write_text('version = 2\n[limits]\nopen_agent_prs = 2\n')
        self.assertEqual(project.enabled_workflows(REPO), sorted(skills.workflows()))
        path.write_text('version = 2\n[workflows]\nenabled = []\n')
        self.assertEqual(project.enabled_workflows(REPO), [])


class ManageTests(unittest.TestCase):
    """list, archive and remove, on projects whose settings are written directly."""

    def setUp(self) -> None:
        give_all()
        self.add(REPO, 'enabled = ["code-review", "dependency-upgrades"]')

    def tearDown(self) -> None:
        for home in (paths.config_home(), paths.cache_home(), paths.state_home()):
            shutil.rmtree(home, ignore_errors=True)

    def add(self, repo: str, workflows: str = '') -> Path:
        path = paths.settings(repo)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'version = 2\n\n[workflows]\n{workflows}\n')
        return path

    def test_list(self) -> None:
        self.assertEqual(projects.added(), [REPO])
        runs = paths.runs(REPO)
        (runs / '20261101-090000-code-review').mkdir(parents=True)
        (runs / '20261103-100500-code-review').mkdir()
        (runs / 'not-a-run').mkdir()
        paths.logs(REPO).mkdir(parents=True)
        (paths.logs(REPO) / '20261102-080000-dependency-upgrades.log').write_text('')
        (entry,) = projects.entries()
        self.assertEqual(
            entry.last_runs,
            {'code-review': '2026-11-03 10:05', 'dependency-upgrades': '2026-11-02 08:00'},
        )
        text = projects.render_list([entry])
        self.assertIn('o/app (active, not cloned)', text)
        self.assertIn('last run 2026-11-03 10:05', text)
        self.add('o/other', 'enabled = []')
        self.assertIn('no workflows enabled', projects.render_list(projects.entries()))
        self.assertIn('No projects added yet', projects.render_list([]))

    def test_archive_and_undo(self) -> None:
        before = paths.settings(REPO).read_text()
        self.assertIn('Archived o/app', projects.archive(REPO, '2026-11-25'))
        self.assertEqual(project.archived(REPO), '2026-11-25')
        self.assertIn('already archived on 2026-11-25', projects.archive(REPO, '2026-12-01'))
        self.assertIn('archived 2026-11-25', projects.render_list(projects.entries()))
        self.assertIn('runs again', projects.unarchive(REPO))
        self.assertEqual(paths.settings(REPO).read_text().rstrip(), before.rstrip())
        self.assertIn('is not archived', projects.unarchive(REPO))

    def test_archive_refusals_and_an_existing_section(self) -> None:
        with self.assertRaisesRegex(projects.ProjectError, 'is not added'):
            projects.archive('o/missing', '2026-11-25')
        path = paths.settings(REPO)
        path.write_text(path.read_text() + '\n[project]\nadded = 2026-11-01\n')
        projects.archive(REPO, '2026-11-25')
        self.assertEqual(
            (project.archived(REPO), project.added(REPO).isoformat()), ('2026-11-25', '2026-11-01')
        )
        projects.unarchive(REPO)
        self.assertIn('added = 2026-11-01', path.read_text())
        self.assertIsNone(project.archived(REPO))

    def test_remove(self) -> None:
        clone, state = paths.clone(REPO), paths.project_state(REPO)
        (clone / '.git').mkdir(parents=True)
        (state / 'runs').mkdir(parents=True)
        removal = projects.removal(REPO)
        self.assertEqual(removal.targets, [paths.settings(REPO), clone, state])
        self.assertIn('leaves everything on GitHub', removal.describe())
        self.assertIn('Removed o/app', projects.remove(removal))
        self.assertFalse(any(p.exists() for p in removal.targets))
        self.assertEqual(projects.added(), [])

    def test_remove_waits_for_a_run(self) -> None:
        (paths.project_state(REPO) / 'code-review.lock').mkdir(parents=True)
        with self.assertRaisesRegex(projects.ProjectError, 'run in progress'):
            projects.removal(REPO)


GH_SCRIPT = """#!/bin/sh
echo "$*" >> "{record}"
case "$1 $2" in
  "api repos/o/app") echo '{{"permissions": {{"push": true}}, "has_discussions": false}}' ;;
  "api repos/o/app/dependabot/alerts?per_page=1") echo '[]' ;;
  "label list") ;;
  "label create") ;;
  *) echo "unexpected: $*" >&2; exit 9 ;;
esac
"""


class CliTests(unittest.TestCase):
    """`mason project add` and `mason run` through the command line, with a fake gh."""

    def setUp(self) -> None:
        give_all()
        self._tmp = tempfile.TemporaryDirectory()
        bin_dir = Path(self._tmp.name)
        self.record = bin_dir / 'calls'
        fake = bin_dir / 'gh'
        fake.write_text(GH_SCRIPT.format(record=self.record))
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self.env = dict(
            os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}', **github_stand_in(bin_dir)
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()
        shutil.rmtree(paths.config_home(), ignore_errors=True)
        shutil.rmtree(paths.cache_home(), ignore_errors=True)

    def mason(self, *args: str, stdin: str = '') -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), *args],
            capture_output=True,
            text=True,
            input=stdin,
            env=self.env,
            check=False,
        )

    def test_add_without_asking(self) -> None:
        result = self.mason('project', 'add', REPO, '--workflow', 'dependency-report', '--yes')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Added o/app', result.stdout)
        self.assertIn('Discussions are turned off', result.stderr)
        self.assertIn('label create automation --repo o/app', self.record.read_text())
        self.assertEqual(project.enabled_workflows(REPO), ['dependency-report'])

        result = self.mason('run', 'code-review', '--project', REPO, '--pr', '1', '--dry-run')
        self.assertEqual(result.returncode, 1)
        self.assertIn('code-review is not enabled for o/app', result.stderr)
        result = self.mason('run', 'dependency-report', '--project', REPO, '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_asks_which_workflows_then_to_go_ahead(self) -> None:
        result = self.mason('project', 'add', REPO, stdin='code-review\nn\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Workflows: code-review', result.stderr)
        self.assertEqual(result.stdout, 'Nothing written.\n')
        self.assertFalse(paths.settings(REPO).exists())

        shutil.rmtree(paths.clone(REPO))  # or the second run fetches it from GitHub
        result = self.mason('project', 'add', REPO, stdin='\ny\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(project.enabled_workflows(REPO), sorted(skills.workflows()))

    def test_list_archive_and_remove(self) -> None:
        self.mason('project', 'add', REPO, '--workflow', 'code-review', '--yes')
        self.assertIn('o/app (active)', self.mason('project', 'list').stdout)
        self.assertIn('Archived', self.mason('project', 'archive', REPO).stdout)
        result = self.mason('run', 'code-review', '--project', REPO, '--pr', '1', '--dry-run')
        self.assertIn('was archived on', result.stderr)
        self.mason('project', 'archive', REPO, '--undo')
        result = self.mason('run', 'code-review', '--project', REPO, '--pr', '1', '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.mason('project', 'remove', REPO, stdin='n\n')
        self.assertEqual(result.stdout, 'Nothing deleted.\n')
        self.assertIn(str(paths.clone(REPO)), result.stderr)
        result = self.mason('project', 'remove', REPO, '--yes')
        self.assertEqual(result.stdout, 'Removed o/app.\n')
        self.assertIn('No projects added yet', self.mason('project', 'list').stdout)

    def test_dry_run_and_no_answer(self) -> None:
        result = self.mason('project', 'add', REPO, '--workflow', 'code-review', '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('label create', self.record.read_text())
        self.assertFalse(paths.settings(REPO).exists())
        result = self.mason('project', 'add', REPO)
        self.assertEqual(result.returncode, 1)
        self.assertIn('give --yes (and --workflow)', result.stderr)


class ProjectArgumentTests(unittest.TestCase):
    """Commands that take a project accept owner/name for mason's clone of it."""

    def tearDown(self) -> None:
        shutil.rmtree(paths.cache_home(), ignore_errors=True)

    def mason(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_by_repository(self) -> None:
        result = self.mason('config', REPO)
        self.assertEqual(result.returncode, 2)
        self.assertIn('o/app has no clone', result.stderr)
        self.assertIn('mason project add o/app', result.stderr)
        make_clone(REPO, paths.clone(REPO))
        result = self.mason('config', REPO)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['repo']['name'], REPO)

    def test_a_directory_still_wins(self) -> None:
        from artifacts.command import project_dir

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(project_dir(tmp), Path(tmp))
        self.assertEqual(project_dir('.'), Path('.'))


if __name__ == '__main__':
    unittest.main()
