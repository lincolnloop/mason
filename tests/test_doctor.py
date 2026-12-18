import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from artifacts import doctor

from . import ROOT
from .identity import give_all


def which_of(*present: str):
    return lambda name: f'/usr/bin/{name}' if name in present else None


def runner(outputs: dict[str, tuple[int, str]]):
    def run(command: Sequence[str]) -> tuple[int, str]:
        return outputs.get(' '.join(command), (0, ''))

    return run


class ParseVersionTests(unittest.TestCase):
    def test_versions(self) -> None:
        self.assertEqual(doctor.parse_version('git version 2.43.0'), (2, 43, 0))
        self.assertEqual(doctor.parse_version('v22.20.1'), (22, 20, 1))
        self.assertEqual(doctor.parse_version('uv 0.9.18 (abc 2026-01-01)'), (0, 9, 18))
        self.assertEqual(doctor.parse_version('gh version 2.60'), (2, 60))

    def test_no_version(self) -> None:
        self.assertIsNone(doctor.parse_version(''))
        self.assertIsNone(doctor.parse_version('command not found'))


class ToolTests(unittest.TestCase):
    git = doctor.TOOLS[0]
    node = next(tool for tool in doctor.TOOLS if tool.name == 'node')

    def test_present(self) -> None:
        check = doctor.check_tool(
            self.git, which_of('git'), runner({'git --version': (0, 'git version 2.43.0\n')})
        )
        self.assertEqual((check.status, check.detail), (doctor.OK, 'git version 2.43.0'))

    def test_missing_required_tool_fails(self) -> None:
        check = doctor.check_tool(self.git, which_of(), runner({}))
        self.assertEqual(check.status, doctor.FAIL)
        self.assertIn('not found on PATH', check.detail)

    def test_missing_optional_tool_warns(self) -> None:
        check = doctor.check_tool(self.node, which_of(), runner({}))
        self.assertEqual(check.status, doctor.WARN)

    def test_version_command_failing(self) -> None:
        check = doctor.check_tool(
            self.git, which_of('git'), runner({'git --version': (1, 'broken')})
        )
        self.assertEqual(check.status, doctor.FAIL)
        self.assertIn('failed', check.detail)

    def test_too_old(self) -> None:
        check = doctor.check_tool(
            self.node, which_of('node'), runner({'node --version': (0, 'v20.11.0')})
        )
        self.assertEqual(check.status, doctor.WARN)
        self.assertIn('20.11.0 found; 22.20 or later', check.detail)

    def test_unreadable_version_against_a_minimum(self) -> None:
        check = doctor.check_tool(
            self.node, which_of('node'), runner({'node --version': (0, 'nightly')})
        )
        self.assertEqual(check.status, doctor.WARN)
        self.assertIn('an unknown version', check.detail)

    def test_new_enough(self) -> None:
        check = doctor.check_tool(
            self.node, which_of('node'), runner({'node --version': (0, 'v24.12.0')})
        )
        self.assertEqual(check.status, doctor.OK)


class OtherCheckTests(unittest.TestCase):
    def test_python(self) -> None:
        self.assertEqual(doctor.check_python((3, 12, 1)).status, doctor.OK)
        self.assertEqual(doctor.check_python((3, 11, 9)).status, doctor.FAIL)

    def test_mason_on_the_path(self) -> None:
        self.assertEqual(doctor.check_command(which_of('mason')).status, doctor.OK)
        check = doctor.check_command(which_of())
        self.assertEqual(check.status, doctor.FAIL)
        self.assertIn('uv tool install', check.detail)

    def test_gh_auth(self) -> None:
        ok = doctor.check_gh_auth(which_of('gh'), runner({'gh auth status': (0, '')}))
        self.assertEqual(ok.status, doctor.OK)
        out = doctor.check_gh_auth(which_of('gh'), runner({'gh auth status': (1, 'no')}))
        self.assertEqual(out.status, doctor.FAIL)
        self.assertEqual(doctor.check_gh_auth(which_of(), runner({})).status, doctor.FAIL)

    def test_tokens_never_show_their_values(self) -> None:
        checks = doctor.check_tokens(
            ['SENTRY_AUTH_TOKEN', 'OTHER'], {'SENTRY_AUTH_TOKEN': 's3cr3t'}
        )
        self.assertEqual([c.status for c in checks], [doctor.OK, doctor.FAIL])
        self.assertNotIn('s3cr3t', doctor.render(checks))

    def test_empty_token_counts_as_unset(self) -> None:
        checks = doctor.check_tokens(['SENTRY_AUTH_TOKEN'], {'SENTRY_AUTH_TOKEN': ''})
        self.assertEqual(checks[0].status, doctor.FAIL)

    def test_unattended_wants_a_claude_token(self) -> None:
        missing = doctor.check_tokens([], {}, unattended=True)
        self.assertEqual([c.status for c in missing], [doctor.WARN])
        present = doctor.check_tokens([], {'CLAUDE_CODE_OAUTH_TOKEN': 'x'}, unattended=True)
        self.assertEqual([c.status for c in present], [doctor.OK])
        self.assertEqual(doctor.check_tokens([], {}), [])

    def test_render_and_failed(self) -> None:
        checks = [
            doctor.Check('git', doctor.OK, 'git version 2.43.0'),
            doctor.Check('node', doctor.WARN, 'not found'),
            doctor.Check('gh auth', doctor.FAIL, 'not logged in'),
        ]
        text = doctor.render(checks)
        self.assertIn('fail  gh auth  not logged in', text)
        self.assertTrue(text.endswith('1 failed, 1 warnings\n'))
        self.assertTrue(doctor.failed(checks))
        self.assertFalse(doctor.failed(checks[:2]))


class ClaudeAuthTests(unittest.TestCase):
    now = datetime(2026, 12, 15, 12, tzinfo=UTC)

    def check(self, status: int, output: str, env: dict[str, str] | None = None):
        run = runner({'claude auth status --json': (status, output)})
        return doctor.check_claude_auth(env or {}, which_of('claude'), run, self.now)

    def status(self, expires: str) -> str:
        return json.dumps({'loggedIn': True, 'loginExpiresAt': expires})

    def test_how_long_the_sign_in_lasts(self) -> None:
        self.assertEqual(self.check(0, self.status('2026-12-30T00:00:00Z')).status, doctor.OK)
        soon = self.check(0, self.status('2026-12-17T00:00:00.5Z'))
        self.assertEqual(soon.status, doctor.WARN)
        self.assertIn('expires in 36 hours', soon.detail)
        self.assertIn(
            'expires in 2 days', self.check(0, self.status('2026-12-18T00:00:00Z')).detail
        )
        gone = self.check(0, self.status('2026-12-15T11:00:00Z'))
        self.assertEqual(gone.status, doctor.FAIL)
        self.assertIn('expired', gone.detail)

    def test_signed_out_or_unreadable(self) -> None:
        for status, output in ((0, '{"loggedIn": false}'), (1, ''), (0, 'not json'), (0, '[]')):
            with self.subTest(output=output):
                self.assertEqual(self.check(status, output).status, doctor.FAIL)
        signed_in = self.check(0, '{"loggedIn": true}')  # no expiry given
        self.assertEqual(signed_in.status, doctor.OK)

    def test_nothing_to_check(self) -> None:
        self.assertIsNone(self.check(1, '', {'CLAUDE_CODE_OAUTH_TOKEN': 'x'}))
        self.assertIsNone(doctor.check_claude_auth({}, which_of(), runner({}), self.now))


class CliTests(unittest.TestCase):
    def test_a_declared_token_is_no_longer_masons_to_check(self) -> None:
        # mason-env is from before 0.10: the skill's pack fetches and checks its own tokens.
        env = {k: v for k, v in os.environ.items() if k != 'SENTRY_AUTH_TOKEN'}
        result = subprocess.run(
            [
                sys.executable,
                '-I',
                str(ROOT / 'bin' / 'artifact'),
                'doctor',
                '--workflow',
                'sentry-errors',
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        said = result.stdout + result.stderr
        self.assertNotIn('SENTRY_AUTH_TOKEN', said)
        self.assertIn('warn  skill sentry-errors', said)
        self.assertIn('declares mason-env, which mason no longer acts on', said)
        self.assertIn('git', said)

    def test_unknown_workflow_is_refused(self) -> None:
        result = subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), 'doctor', '--workflow', 'nope'],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn('nope is not an installed workflow', result.stderr)


class GithubAccessTests(unittest.TestCase):
    def test_problems_fail(self) -> None:
        checks = doctor.check_github('o/app', ['the GitHub login can only read'], False, True)
        self.assertEqual(
            [(c.status, c.detail) for c in checks],
            [(doctor.FAIL, 'the GitHub login can only read')],
        )

    def test_a_missing_label_fails_with_the_command_that_creates_it(self) -> None:
        (check,) = doctor.check_github('o/app', [], True, True)
        self.assertEqual(check.status, doctor.FAIL)
        self.assertIn('`gh label create automation --repo o/app`', check.detail)

    def test_ok_says_whether_anything_publishes(self) -> None:
        self.assertIn(
            'can publish to o/app', doctor.check_github('o/app', [], False, True)[0].detail
        )
        self.assertIn('only read o/app', doctor.check_github('o/app', [], False, False)[0].detail)

    def test_the_project_is_checked_as_its_identity(self) -> None:
        from unittest import mock

        from artifacts import cli, project, projects

        calls = []

        def gh(args: Sequence[str], env: dict | None = None, project=None) -> tuple[int, str, str]:
            calls.append(project)
            if args[:2] == ['api', 'repos/o/app']:
                return 0, json.dumps({'permissions': {'push': False}}), ''
            if args[0] == 'api':
                return 0, '[]', ''
            return 0, '', ''

        with (
            mock.patch.object(project, 'repo_of', return_value='o/app'),
            mock.patch.object(project, 'enabled_workflows', return_value=['code-review']),
            mock.patch.object(projects, 'gh', gh),
        ):
            checks = cli._github_access('client/app')
            self.assertEqual({c.status for c in checks}, {doctor.FAIL})
            self.assertIn('can only read', checks[0].detail)
            self.assertEqual(set(calls), {'client/app'})
        with (
            mock.patch.object(project, 'repo_of', return_value='o/app'),
            mock.patch.object(project, 'enabled_workflows', return_value=['example-investigation']),
            mock.patch.object(projects, 'gh', gh),
        ):
            (check,) = cli._github_access('client/app')
            self.assertEqual(
                (check.status, check.detail), (doctor.OK, 'its workflows only read o/app')
            )

    def test_a_project_that_cant_be_read_fails(self) -> None:
        from unittest import mock

        from artifacts import cli, project

        with mock.patch.object(
            project, 'repo_of', side_effect=project.ConfigError('no such project')
        ):
            (check,) = cli._github_access('o/app')
        self.assertEqual((check.status, check.detail), (doctor.FAIL, 'no such project'))


class ActingAsTests(unittest.TestCase):
    """Who a project acts as and where it publishes, said before it acts."""

    def setUp(self) -> None:
        give_all()

    def tearDown(self) -> None:
        import shutil

        from artifacts import paths

        shutil.rmtree(paths.config_home(), ignore_errors=True)

    def test_said_for_each_workflow(self) -> None:
        from artifacts import cli, paths

        path = paths.settings('client/app')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "version = 2\n[repo]\nname = 'o/app'\n[workflows]\n"
            "enabled = ['dependency-report', 'code-review']\n"
            "[dependency-report]\npublish = ['issue', 'file:reports']\n"
            '[code-review]\npublish = []\n',
            encoding='utf-8',
        )
        said = cli._acting_as('client/app')
        self.assertIn('client/app acts on o/app as cmd:echo test-token', said)
        self.assertIn(
            f'dependency-report publishes to issue in o/app, file:{tempfile.gettempdir()}/reports',
            said,
        )
        self.assertIn('code-review publishes to nowhere: it is kept only', said)
        self.assertIn('no GitHub identity for group lost', cli._acting_as('lost/app'))


class VersionFlagTests(unittest.TestCase):
    def test_mason_version_flag_gives_the_release(self) -> None:
        result = subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), '--version'],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        self.assertEqual(result.returncode, 0)
        self.assertRegex(result.stdout, r'^mason \d+\.\d+')


class PackAccessTests(unittest.TestCase):
    def setUp(self) -> None:
        give_all()
        from artifacts import packs

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name)
        self.example = [p for p in packs.installed().packs if p.name == 'example']

    def checked(self) -> list[tuple[str, str, str]]:
        found = doctor.check_pack_access(self.example, self.project, 'o/app')
        return [(c.name, c.status, c.detail) for c in found]

    def test_what_the_pack_checks(self) -> None:
        self.assertEqual(
            self.checked(), [('pack example', 'ok', 'reaches the example service for o/app')]
        )
        (self.project / 'EXAMPLE_EXPIRING').touch()
        self.assertEqual(
            self.checked()[1], ('pack example', 'warn', 'the example login expires in 2 days')
        )
        (self.project / 'EXAMPLE_LOCKED').touch()
        self.assertEqual(self.checked()[0][1], 'fail')

    def test_a_broken_or_odd_check_is_a_failure_not_a_crash(self) -> None:
        (self.project / 'EXAMPLE_BROKEN').touch()
        self.assertEqual(
            self.checked(),
            [('pack example', 'fail', 'its checks failed: RuntimeError: a check that breaks')],
        )

        class Odd:
            name = 'odd'

            @staticmethod
            def checks(project, name):
                return [('maybe', 'x'), 'not a pair']

        found = doctor.check_pack_access([Odd()], self.project, 'o/app')
        self.assertEqual([c.status for c in found], ['fail', 'fail'])
        self.assertIn("status 'maybe'", found[0].detail)

    def test_a_pack_without_checks_is_left_out(self) -> None:
        class Quiet:
            name = 'quiet'
            checks = None

        self.assertEqual(doctor.check_pack_access([Quiet()], self.project, 'o/app'), [])


class JsonTests(unittest.TestCase):
    def test_the_checks_as_json(self) -> None:
        checks = [
            doctor.Check('git', doctor.OK, 'git 2.47'),
            doctor.Check('pack x', doctor.WARN, 'soon'),
        ]
        self.assertEqual(
            json.loads(doctor.to_json(checks)),
            {
                'ok': True,
                'checks': [
                    {'name': 'git', 'status': 'ok', 'detail': 'git 2.47'},
                    {'name': 'pack x', 'status': 'warn', 'detail': 'soon'},
                ],
            },
        )
        checks.append(doctor.Check('gh', doctor.FAIL, 'not logged in'))
        self.assertFalse(json.loads(doctor.to_json(checks))['ok'])

    def test_through_mason_it_is_on_stdout_either_way(self) -> None:
        result = subprocess.run(
            [sys.executable, '-I', str(ROOT / 'bin' / 'artifact'), 'doctor', '--json'],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        found = json.loads(result.stdout)
        self.assertEqual(result.returncode, 0 if found['ok'] else 1, result.stderr)
        self.assertIn('git', [c['name'] for c in found['checks']])
        self.assertEqual(result.stderr, '')


if __name__ == '__main__':
    unittest.main()
