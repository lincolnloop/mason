import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from artifacts import detect, paths, runner, skills, workspace

from . import HOME, ROOT
from .identity import give_all
from .test_projects import github_stand_in

STATE = Path('/state/o/app')
SKILLS = Path('/data/mason')


def mason(*args: str, cwd: Path | None = None, env: dict | None = None):
    return subprocess.run(
        [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
        env=env,
    )


class PromptTests(unittest.TestCase):
    def test_the_request_and_the_mode(self) -> None:
        self.assertEqual(
            runner.prompt('dependency-report'), 'Run the dependency report for this project.'
        )
        self.assertEqual(
            runner.prompt('dependency-report', request='for October 2026', unattended=True),
            'Run the dependency report for this project (for October 2026), unattended.',
        )

    def test_code_review_needs_a_pr(self) -> None:
        with self.assertRaisesRegex(ValueError, 'give --pr'):
            runner.prompt('code-review')
        self.assertIn('pull request #7', runner.prompt('code-review', pr=7))


class HeadlessCommandTests(unittest.TestCase):
    def test_command(self) -> None:
        command = runner.command(
            Path('/work/app'), STATE, 'dependency-upgrades', ('Bash(docker *)',)
        )
        self.assertEqual(command[:2], ['claude', '-p'])
        self.assertIn('unattended', command[2])
        self.assertIn('The project ($PROJECT) is /work/app', command[2])
        self.assertIn('its runs are kept under /state/o/app', command[2])
        self.assertIn('redirect output to a file', command[2])
        self.assertEqual(command[command.index('--add-dir') + 1], '/state/o/app')
        self.assertEqual(command[command.index('--permission-mode') + 1], 'dontAsk')
        allowed = command[command.index('--allowedTools') + 1 : command.index('--disallowedTools')]
        self.assertIn('Bash(make *)', allowed)
        self.assertIn('Bash(docker *)', allowed)
        denied = command[command.index('--disallowedTools') + 1 :]
        # A session reaches GitHub only through mason: no gh, and no git that goes over the network.
        for refused in ('Bash(gh *)', 'Bash(git push *)', 'Bash(git -C * fetch *)'):
            self.assertIn(refused, denied)
        self.assertNotIn('Bash(gh *)', allowed)

    def test_skills_kept_for_mason_are_added(self) -> None:
        command = runner.command(Path('/work/app'), STATE, 'dependency-report', skills=SKILLS)
        added = [command[i + 1] for i, arg in enumerate(command) if arg == '--add-dir']
        self.assertEqual(added, ['/state/o/app', '/data/mason'])

    def test_only_skill_changes_runs_masons_checks(self) -> None:
        command = runner.command(Path('/work/app'), STATE, 'skill-changes')
        self.assertIn('Bash(uv run --locked python -m unittest *)', command)
        self.assertNotIn('Bash(npm *)', command)
        retrospective = runner.command(Path('/work/app'), STATE, 'dependency-retrospective')
        self.assertNotIn('Bash(uv run --locked python -m unittest *)', retrospective)

    def test_only_the_installed_mason_runs_python(self) -> None:
        command = runner.command(Path('/work/app'), STATE, 'dependency-upgrades')
        self.assertIn('Bash(mason run-start *)', command)
        self.assertFalse([tool for tool in command if tool.startswith('Bash(python')])

    def test_a_session_runs_only_the_mason_commands_its_workflow_uses(self) -> None:
        # Its pack's commands, and mason's own for a run: not another pack's, nor the person's
        # (approving, publishing, starting runs, settings), nor any other.
        mine = runner.command(Path('/work/app'), STATE, 'example-report')
        self.assertIn('Bash(mason example-tally *)', mine)
        self.assertIn('Bash(mason pr *)', mine)
        for command in ('approve', 'dismiss', 'publish', 'run', 'run-due', 'project', 'skills'):
            self.assertNotIn(f'Bash(mason {command} *)', mine)
        self.assertNotIn('Bash(mason *)', mine)
        self.assertNotIn('Bash(mason results publish *)', mine)
        # A workflow no pack ships gets mason's own commands only.
        other = runner.command(Path('/work/app'), STATE, 'dependency-upgrades')
        self.assertNotIn('Bash(mason example-tally *)', other)

    def test_code_review_runs_nothing_from_the_pr(self) -> None:
        command = runner.command(Path('/work/app'), STATE, 'code-review', pr=7)
        for tool in ('Bash(make *)', 'Bash(npm *)', 'Bash(uv run --locked python -m unittest *)'):
            self.assertNotIn(tool, command)

    def test_doctor_command_checks_the_workflow(self) -> None:
        self.assertEqual(
            runner.doctor_command('sentry-errors'),
            ['mason', 'doctor', '--workflow', 'sentry-errors', '--unattended'],
        )

    def test_sentry_workflows_declare_their_token(self) -> None:
        for name in ('sentry-errors', 'sentry-retrospective'):
            self.assertIn('SENTRY_AUTH_TOKEN', skills.workflows()[name].env)
        self.assertEqual(skills.workflows()['code-review'].env, ())


class InteractiveCommandTests(unittest.TestCase):
    def test_starts_the_agent_with_the_request_typed_in(self) -> None:
        command = runner.interactive_command(
            Path('/work/app'), STATE, 'dependency-report', SKILLS, request='for October 2026'
        )
        self.assertEqual(command[0], 'claude')
        self.assertTrue(command[1].startswith('Run the dependency report for this project'))
        self.assertIn('(for October 2026)', command[1])
        self.assertNotIn('unattended', command[1])
        self.assertNotIn('-p', command)
        self.assertNotIn('--permission-mode', command)  # the person's own settings apply
        self.assertEqual(command[2:6], ['--add-dir', '/state/o/app', '--add-dir', '/data/mason'])
        # The person's own settings apply, except that gh and git's network are refused.
        self.assertEqual(command[6:], ['--disallowedTools', *runner.DENIED_TOOLS])

    def test_without_skills_kept_for_mason(self) -> None:
        command = runner.interactive_command(Path('/work/app'), STATE, 'dependency-report')
        self.assertEqual(command[2:4], ['--add-dir', '/state/o/app'])


class EnvironmentTests(unittest.TestCase):
    def test_marked_unattended_without_pythonpath(self) -> None:
        env = runner.environment('timer', {'PATH': '/bin', 'PYTHONPATH': '/project'})
        self.assertEqual(env, {'PATH': '/bin', 'MASON_UNATTENDED': '1', 'MASON_TRIGGER': 'timer'})

    def test_only_the_allowed_variables_reach_a_session(self) -> None:
        base = {
            'PATH': '/bin', 'HOME': '/home/me', 'LC_ALL': 'C', 'XDG_CONFIG_HOME': '/c',
            'GH_TOKEN': 'mine', 'GITHUB_TOKEN': 'mine', 'SENTRY_AUTH_TOKEN': 'theirs',
            'SSH_AUTH_SOCK': '/agent', 'AWS_SECRET_ACCESS_KEY': 'k', 'NODE_ENV': 'test',
        }  # fmt: skip
        env = runner.environment(
            None, base, identity={'GIT_AUTHOR_NAME': 'bot'}, extra=('NODE_ENV',)
        )
        self.assertEqual(
            env,
            {
                'PATH': '/bin', 'HOME': '/home/me', 'LC_ALL': 'C', 'XDG_CONFIG_HOME': '/c',
                'NODE_ENV': 'test', 'GIT_AUTHOR_NAME': 'bot',
            },
        )  # fmt: skip

    def test_configured_variables(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            env = {'XDG_CONFIG_HOME': home}
            self.assertEqual(runner.configured_variables(env), ())
            config = paths.config_file(env)
            config.parent.mkdir(parents=True)
            config.write_text("[session]\nvariables = ['NODE_ENV', 'DJANGO_SETTINGS_MODULE']\n")
            self.assertEqual(
                runner.configured_variables(env), ('NODE_ENV', 'DJANGO_SETTINGS_MODULE')
            )
            for text, said in (
                ("[session]\nvariables = ['GH_TOKEN']\n", 'GitHub'),
                ("[session]\nvariables = 'NODE_ENV'\n", 'list'),
                ('[session\n', 'config.toml'),
            ):
                with self.subTest(text=text):
                    config.write_text(text)
                    with self.assertRaisesRegex(runner.SessionError, said):
                        runner.configured_variables(env)

    def test_drops_masons_own_virtualenv(self) -> None:
        env = runner.environment(
            'timer', {'PATH': '/uv/env/bin:/usr/bin', 'VIRTUAL_ENV': '/uv/env'}
        )
        self.assertNotIn('VIRTUAL_ENV', env)
        self.assertEqual(env['PATH'], '/usr/bin')

    def test_log_path(self) -> None:
        log = runner.log_path(
            Path('/state/o/app/logs'),
            'dependency-upgrades',
            datetime(2026, 11, 11, 9, 30, tzinfo=UTC),
        )
        self.assertEqual(log, Path('/state/o/app/logs/20261111-093000-dependency-upgrades.log'))

    def test_run_sets_the_environment_and_logs(self) -> None:
        with tempfile.TemporaryDirectory() as logs, tempfile.TemporaryDirectory() as project:
            code = 'import os; e = os.environ; print(e["MASON_UNATTENDED"], e["MASON_TRIGGER"])'
            status, log = runner.run(
                Path(logs),
                Path(project),
                'dependency-upgrades',
                [sys.executable, '-c', code],
                'systemd timer',
            )
            self.assertEqual(status, 0)
            self.assertEqual(log.read_text(encoding='utf-8'), '1 systemd timer\n')


class WorkspaceTests(unittest.TestCase):
    """mason's clone, made and fetched with plain git, from a local stand-in for GitHub."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.env = dict(os.environ, **github_stand_in(self.tmp, ('o/app', 'o/other')))
        self.url = 'https://github.com/o/app.git'

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_clones_then_fetches(self) -> None:
        target = self.tmp / 'repos' / 'o' / 'app'
        said = workspace.ensure_clone('o/app', target, self.url, self.env)
        self.assertIn('cloned o/app', said)
        self.assertEqual(detect.repo_name(target), 'o/app')
        self.assertIn('fetched', workspace.ensure_clone('o/app', target, self.url, self.env))

    def test_a_pull_requests_head_is_fetched_for_the_session(self) -> None:
        target = self.tmp / 'repos' / 'o' / 'app'
        workspace.ensure_clone('o/app', target, self.url, self.env)
        bare = self.tmp / 'remote' / 'o/app.git'
        head = subprocess.run(
            ['git', '-C', str(bare), 'rev-parse', 'HEAD'], capture_output=True, text=True,
            check=True,
        ).stdout.strip()  # fmt: skip
        subprocess.run(['git', '-C', str(bare), 'update-ref', 'refs/pull/7/head', head], check=True)
        said = workspace.fetch_pr(target, self.url, 7, self.env)
        self.assertIn('refs/mason/pr/7', said)
        found = subprocess.run(
            ['git', '-C', str(target), 'rev-parse', 'refs/mason/pr/7'], capture_output=True,
            text=True, check=True,
        ).stdout.strip()  # fmt: skip
        self.assertEqual(found, head)
        with self.assertRaisesRegex(workspace.WorkspaceError, 'fetch'):
            workspace.fetch_pr(target, self.url, 8, self.env)

    def test_a_checkout_gets_origins_branches_and_nothing_else(self) -> None:
        checkout = self.tmp / 'checkout'
        workspace.ensure_clone('o/app', checkout, self.url, self.env)
        subprocess.run(
            ['git', '-C', str(checkout), 'remote', 'set-url', 'origin', 'git@github.com:o/app.git'],
            check=True,
        )
        bare = self.tmp / 'remote' / 'o/app.git'
        head = subprocess.run(
            ['git', '-C', str(bare), 'rev-parse', 'HEAD'], capture_output=True, text=True,
            check=True,
        ).stdout.strip()  # fmt: skip
        subprocess.run(['git', '-C', str(bare), 'branch', 'later', head], check=True)
        self.assertIn('fetched', workspace.fetch_checkout(checkout, self.url, self.env))
        found = subprocess.run(
            ['git', '-C', str(checkout), 'rev-parse', 'origin/later'], capture_output=True,
            text=True, check=True,
        ).stdout.strip()  # fmt: skip
        self.assertEqual(found, head)
        # The developer's remote is theirs: left as it was.
        self.assertEqual(detect.repo_name(checkout), 'o/app')
        url = subprocess.run(
            ['git', '-C', str(checkout), 'config', 'remote.origin.url'], capture_output=True,
            text=True, check=True,
        ).stdout.strip()  # fmt: skip
        self.assertEqual(url, 'git@github.com:o/app.git')

    def test_will_not_clone_over_something_else(self) -> None:
        target = self.tmp / 'busy'
        target.mkdir()
        (target / 'notes.txt').write_text('mine')
        with self.assertRaisesRegex(workspace.WorkspaceError, 'is not a clone'):
            workspace.ensure_clone('o/app', target, self.url, self.env)
        # Nor fetch another repository into a clone, as one project's settings copied would.
        other = self.tmp / 'other'
        workspace.ensure_clone('o/other', other, 'https://github.com/o/other.git', self.env)
        with self.assertRaisesRegex(workspace.WorkspaceError, 'is a clone of o/other'):
            workspace.ensure_clone('o/app', other, self.url, self.env)

    def test_failures_are_reported(self) -> None:
        with self.assertRaisesRegex(workspace.WorkspaceError, 'git clone --quiet .* failed'):
            workspace.ensure_clone(
                'o/missing', self.tmp / 'x', 'https://github.com/o/missing.git',
                dict(self.env, GIT_CONFIG_GLOBAL=str(self.tmp / 'none'), GIT_TERMINAL_PROMPT='0',
                     GIT_ALLOW_PROTOCOL='file'),
            )  # fmt: skip


class RunCommandTests(unittest.TestCase):
    """`mason run`, through the command line, without starting an agent (--dry-run)."""

    def setUp(self) -> None:
        give_all()
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)
        git = ['git', '-C', str(self.project)]
        subprocess.run(['git', 'init', '-q', str(self.project)], check=True)
        subprocess.run([*git, 'remote', 'add', 'origin', 'git@github.com:o/app.git'], check=True)
        # A run fetches the checkout first, from a stand-in for GitHub.
        self._github = tempfile.TemporaryDirectory()
        stand_in = github_stand_in(Path(self._github.name))
        saved = {k: os.environ.get(k) for k in stand_in}
        os.environ.update(stand_in)
        for key, value in saved.items():
            self.addCleanup(
                os.environ.__setitem__ if value is not None else os.environ.pop, key,
                *((value,) if value is not None else (None,)),
            )  # fmt: skip

    def tearDown(self) -> None:
        self._tmp.cleanup()
        self._github.cleanup()
        shutil.rmtree(paths.data_home(), ignore_errors=True)

    def test_a_run_waits_for_its_pack_to_reach_its_service(self) -> None:
        (self.project / 'EXAMPLE_LOCKED').touch()
        self.addCleanup(shutil.rmtree, paths.project_state('o/app'), True)
        refused = mason('run', 'example-report', '--project', str(self.project), '--unattended')
        self.assertEqual(refused.returncode, 1)
        self.assertIn(
            'pack example: fail: no login to the example service for o/app', refused.stderr
        )
        self.assertIn("example-report not started: the example pack can't reach", refused.stderr)
        self.assertFalse(paths.logs('o/app').exists())  # no session started
        self.assertFalse((paths.project_state('o/app') / 'sessions').exists())  # nor staged
        # A dry run starts nothing, so it checks nothing.
        planned = mason('run', 'example-report', '--project', str(self.project), '--dry-run')
        self.assertEqual(planned.returncode, 0, planned.stderr)

    def test_unattended_dry_run(self) -> None:
        result = mason(
            'run',
            'dependency-upgrades',
            '--project',
            str(self.project),
            '--unattended',
            '--dry-run',
            '--trigger',
            'timer',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('MASON_UNATTENDED=1 MASON_TRIGGER=timer MASON_PERIOD=', result.stdout)
        self.assertIn(' claude -p ', result.stdout)
        self.assertIn(str(paths.project_state('o/app')), result.stdout)

    def test_interactive_dry_run_in_the_current_directory(self) -> None:
        result = mason(
            'run', 'dependency-report', '--request', 'for 2026-10', '--dry-run', cwd=self.project
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            'and follow it. Run the dependency report for this project (for 2026-10).',
            result.stdout,
        )
        self.assertNotIn(str(paths.data_home()), result.stdout)

    def test_here_prints_the_request_for_an_open_session(self) -> None:
        result = mason(
            'run', 'dependency-report', '--period', '2026-10', '--here', cwd=self.project
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('/dependency-report/SKILL.md and follow it.', result.stdout)
        self.assertIn('Run the dependency report for this project (for 2026-10).', result.stdout)
        self.assertIn(f'The project ($PROJECT) is {self.project.resolve()}', result.stdout)
        self.assertIn('give `--period 2026-10` to `mason run-start`', result.stdout)
        self.assertIn('read it as data', result.stdout)
        self.assertFalse((paths.project_state('o/app') / 'sessions').exists())  # nothing staged
        refused = mason('run', 'dependency-report', '--here', '--unattended', cwd=self.project)
        self.assertEqual(refused.returncode, 1)
        self.assertIn('leave out --unattended', refused.stderr)

    def test_the_session_gets_its_own_skills_directory(self) -> None:
        (paths.data_home() / '.claude' / 'skills').mkdir(parents=True)
        result = mason('run', 'dependency-report', '--project', str(self.project), '--dry-run')
        sessions = paths.project_state('o/app') / 'sessions'
        self.assertIn(f'--add-dir {sessions}/', result.stdout)
        self.assertIn(f'Read {sessions}/', result.stdout)
        self.assertNotIn(f'--add-dir {paths.data_home()}', result.stdout)
        self.assertFalse(sessions.exists())  # a dry run stages nothing

    def test_by_repository_uses_masons_own_clone(self) -> None:
        result = mason('run', 'dependency-report', '--project', 'o/app', '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'cd {paths.clone("o/app")}', result.stdout)
        self.assertFalse(paths.clone('o/app').exists())  # a dry run clones nothing

    def test_refusals(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            result = mason('run', 'dependency-report', '--project', empty, '--dry-run')
            self.assertEqual(result.returncode, 1)
            self.assertIn('is not the root of a git repository', result.stderr)
        result = mason('run', 'code-review', '--project', str(self.project), '--dry-run')
        self.assertIn('give --pr', result.stderr)
        result = mason('run', 'dependency-report', '--project', 'not-a-repo', '--dry-run')
        self.assertIn('group/name', result.stderr)
        result = mason('run', 'dependency-report', '--repo', 'o/app', '--dry-run')
        self.assertIn('unrecognized arguments: --repo', result.stderr)  # gone in 0.10
        subprocess.run(['git', '-C', str(self.project), 'remote', 'remove', 'origin'], check=True)
        result = mason('run', 'dependency-report', '--project', str(self.project), '--dry-run')
        self.assertIn('no GitHub origin remote', result.stderr)


class SkillsCommandTests(unittest.TestCase):
    """`mason skills`, with a fake `npx` that records how it was called."""

    def setUp(self) -> None:
        give_all()
        self._tmp = tempfile.TemporaryDirectory()
        bin_dir = Path(self._tmp.name)
        self.record = bin_dir / 'calls'
        npx = bin_dir / 'npx'
        npx.write_text(f'#!/bin/sh\necho "$(pwd)|$DISABLE_TELEMETRY|$*" >> {self.record}\n')
        npx.chmod(npx.stat().st_mode | stat.S_IEXEC)
        self.env = dict(os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}', HOME=str(HOME))

    def tearDown(self) -> None:
        self._tmp.cleanup()
        shutil.rmtree(paths.data_home(), ignore_errors=True)

    def calls(self) -> list[list[str]]:
        return [line.split('|') for line in self.record.read_text().splitlines()]

    def test_install_for_mason_sessions_only(self) -> None:
        result = mason('skills', 'install', 'org/mason@v1', env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('mason run sessions only', result.stdout)
        ((cwd, telemetry, args),) = self.calls()
        self.assertEqual(Path(cwd), paths.data_home())
        self.assertEqual(telemetry, '1')
        self.assertIn('add org/mason@v1 -y -a claude-code --skill *', args)
        self.assertNotIn('-g', args.split())

    def test_install_globally(self) -> None:
        mason('skills', 'install', 'org/mason@v1', '--global', '--agent', 'codex', env=self.env)
        ((cwd, _, args),) = self.calls()
        self.assertEqual(Path(cwd), HOME)
        self.assertEqual(args.split()[-1], '-g')
        self.assertIn('-a codex', args)


if __name__ == '__main__':
    unittest.main()
