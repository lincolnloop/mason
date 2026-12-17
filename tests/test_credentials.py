import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from artifacts import credentials, inbox, paths, project

REPO = 'acme/app'


class Clean(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        shutil.rmtree(paths.config_home(), ignore_errors=True)

    def write(self, path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def script(self, name: str, body: str) -> Path:
        """An executable that does `body` (shell), to name as a `cmd:` secret."""
        path = self.write(self.tmp / name, f'#!/bin/sh\n{body}\n')
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def project_settings(self, repo: str, credentials_table: str) -> Path:
        return self.write(paths.settings(repo), f'version = 1\n[credentials]\n{credentials_table}')


class ReadTests(Clean):
    def test_check(self) -> None:
        self.assertEqual(credentials.check({'github': 'gh:bot', 'git_name': 'mason'}), [])
        self.assertEqual(
            credentials.check({'github': 'vault:x', 'token': 'y', 'host': 3}),
            [
                'token: is not a known field',
                'host: must be a string',
                "github: is 'gh:<account>', 'cmd:<command>' or 'env:<VARIABLE>'",
            ],
        )
        self.assertEqual(credentials.check('x'), ['must be a table'])
        # Read before 0.10, now ignored rather than refused: `mason doctor` says to remove it.
        self.assertEqual(credentials.check({'env_file': '~/.config/mason/env.acme'}), [])
        for good in ('env:ACME_TOKEN', 'cmd:secret-tool lookup service github'):
            self.assertEqual(credentials.check({'github': good}), [])
        self.assertEqual(
            credentials.check({'github': "cmd:unterminated 'quote"}),
            ["github: is 'gh:<account>', 'cmd:<command>' or 'env:<VARIABLE>'"],
        )
        self.assertIn(
            '$.credentials: token: is not a known field',
            project.check({'credentials': {'token': 'x'}}),
        )

    def test_the_project_over_its_owner(self) -> None:
        self.write(
            credentials.group_settings('acme'),
            "[credentials]\ngit_name = 'acme bot'\nhost = 'gh.acme.example'\n",
        )
        self.project_settings(REPO, "git_name = 'app bot'\n")
        found = credentials.load(REPO)
        self.assertEqual((found.get('git_name'), found.get('host')), ('app bot', 'gh.acme.example'))
        self.assertIn('host = gh.acme.example  (', found.describe())
        self.assertIn('no [credentials] set', credentials.load('other/app').describe())


class EnvironmentTests(Clean):
    def test_no_credentials_leaves_the_environment(self) -> None:
        self.assertEqual(credentials.environment(REPO, base={'GH_TOKEN': 'x'}), {'GH_TOKEN': 'x'})

    def test_no_service_tokens_are_added_or_read_from_files(self) -> None:
        acme = self.write(self.tmp / 'env.acme', 'SENTRY_AUTH_TOKEN=from-a-file\n')
        self.write(paths.config_home() / 'env', 'SHARED_TOKEN=shared\n')
        self.project_settings(
            REPO,
            f"env_file = '{acme}'\ngithub = 'env:ACME_GH_TOKEN'\ngit_name = 'acme bot'\n"
            "git_email = 'bot@acme.example'\n",
        )
        base = {'PATH': '/bin', 'GH_TOKEN': 'mine', 'GITHUB_TOKEN': 'mine', 'ACME_GH_TOKEN': 'acme'}
        self.assertEqual(
            credentials.environment(REPO, base=base),
            {
                'PATH': '/bin',
                'ACME_GH_TOKEN': 'acme',
                'GH_TOKEN': 'acme',
                'GIT_AUTHOR_NAME': 'acme bot',
                'GIT_COMMITTER_NAME': 'acme bot',
                'GIT_AUTHOR_EMAIL': 'bot@acme.example',
                'GIT_COMMITTER_EMAIL': 'bot@acme.example',
            },
        )

    def test_a_github_token_from_a_command(self) -> None:
        good = self.script('good', 'echo cmd-token')
        self.project_settings(REPO, f"github = 'cmd:{good}'\n")
        self.assertEqual(credentials.environment(REPO, base={})['GH_TOKEN'], 'cmd-token')
        bad = self.script('bad', 'echo secret-on-stdout; exit 3')
        self.project_settings(REPO, f"github = 'cmd:{bad}'\n")
        with self.assertRaisesRegex(credentials.CredentialError, 'failed with status 3') as said:
            credentials.environment(REPO, base={})
        self.assertNotIn('secret-on-stdout', str(said.exception))

    def test_a_gh_account_and_a_host(self) -> None:
        self.project_settings(REPO, "github = 'gh:acme-bot'\nhost = 'gh.acme.example'\n")
        asked = []

        def token(account: str, host: str | None) -> str:
            asked.append((account, host))
            return 'bot-token'

        found = credentials.environment(REPO, base={}, gh_token=token)
        self.assertEqual(asked, [('acme-bot', 'gh.acme.example')])
        self.assertEqual(
            found,
            {
                'GH_TOKEN': 'bot-token',
                'GH_HOST': 'gh.acme.example',
                'GH_ENTERPRISE_TOKEN': 'bot-token',
            },
        )

    def test_a_missing_token_is_refused(self) -> None:
        self.project_settings(REPO, "github = 'env:ACME_GH_TOKEN'\n")
        with self.assertRaisesRegex(credentials.CredentialError, 'ACME_GH_TOKEN is not set'):
            credentials.environment(REPO, base={})

    def test_activate(self) -> None:
        self.project_settings(REPO, "git_name = 'acme bot'\n")
        saved = dict(os.environ)
        try:
            credentials.activate(REPO)
            self.assertEqual(os.environ['GIT_AUTHOR_NAME'], 'acme bot')
        finally:
            os.environ.clear()
            os.environ.update(saved)


class TokenTests(unittest.TestCase):
    def fake(self, headers: str, status: int = 0):
        def run(command, **kwargs):
            body = '{"login": "acme-bot"}'
            return subprocess.CompletedProcess(
                command, status, f'HTTP/2.0 200 OK\r\n{headers}\r\n\r\n{body}', 'boom'
            )

        return run

    def test_classic_scopes_and_expiry(self) -> None:
        soon = (datetime.now(UTC) + timedelta(days=5)).strftime('%Y-%m-%d %H:%M:%S UTC')
        found = credentials.token_checks(
            {},
            self.fake(
                f'X-Oauth-Scopes: read:org\r\nGithub-Authentication-Token-Expiration: {soon}'
            ),
        )
        self.assertEqual(found[0], ('ok', 'acts as acme-bot'))
        self.assertEqual(found[1][0], 'fail')
        self.assertIn('without the repo scope', found[1][1])
        self.assertEqual(found[2][0], 'warn')

    def test_fine_grained_and_failures(self) -> None:
        found = credentials.token_checks({}, self.fake('Content-Type: application/json'))
        self.assertIn('fine-grained', found[1][1])
        self.assertEqual(
            credentials.token_checks({}, self.fake('', status=1))[0], ('fail', 'gh api user: boom')
        )


class AgentTokenTests(Clean):
    def config(self, text: str) -> None:
        self.write(paths.config_file(), text)

    def test_none_named(self) -> None:
        self.assertIsNone(credentials.agent_token())
        self.config("[store]\npath = '/tmp/x'\n")
        self.assertIsNone(credentials.agent_token())
        self.assertEqual(credentials.with_agent_token({'PATH': '/bin'}), {'PATH': '/bin'})

    def test_fetched_when_the_environment_has_none(self) -> None:
        agent = self.script('agent', 'echo agent-token')
        self.config(f"[agent]\ntoken = 'cmd:{agent}'\n")
        self.assertEqual(credentials.with_agent_token({})['CLAUDE_CODE_OAUTH_TOKEN'], 'agent-token')
        # A token the developer set by their own means is used as it is.
        for variable in credentials.AGENT_VARIABLES:
            self.assertEqual(
                credentials.with_agent_token({variable: 'theirs'}), {variable: 'theirs'}
            )

    def test_refusals(self) -> None:
        for text, said in (
            ("[agent]\ntoken = 'vault:x'\n", 'a secret is named'),
            ('[agent]\ntoken = 3\n', 'a secret is named'),
            ("agent = 'x'\n", 'must be a table'),
            ('[agent\n', 'config.toml'),
        ):
            with self.subTest(text=text):
                self.config(text)
                with self.assertRaisesRegex(credentials.CredentialError, said):
                    credentials.with_agent_token({})
        self.config("[agent]\ntoken = 'env:NOT_SET_HERE'\n")
        with self.assertRaisesRegex(credentials.CredentialError, 'NOT_SET_HERE is not set'):
            credentials.with_agent_token({})


class ScopeTests(unittest.TestCase):
    def test_scopes_mason_never_needs_are_warned_of(self) -> None:
        def run(command, **kwargs):
            headers = 'X-Oauth-Scopes: repo, delete_repo, admin:org'
            return subprocess.CompletedProcess(
                command, 0, f'HTTP/2.0 200 OK\r\n{headers}\r\n\r\n{{"login": "me"}}', ''
            )

        found = credentials.token_checks({}, run)
        self.assertEqual(found[1][0], 'ok')
        self.assertEqual(found[2][0], 'warn')
        self.assertIn('admin:org, delete_repo', found[2][1])


class InboxTests(Clean):
    def test_each_project_is_read_with_its_own_token(self) -> None:
        bin_dir = self.tmp / 'bin'
        bin_dir.mkdir()
        record = self.tmp / 'tokens'
        fake = bin_dir / 'gh'
        fake.write_text(f'#!/bin/sh\necho "$GH_TOKEN" >> {record}\necho "[]"\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self.project_settings(REPO, "github = 'env:ACME'\n")
        self.write(paths.settings('other/app'), 'version = 1\n')
        env = dict(
            os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}', GH_TOKEN='mine', ACME='acme-token'
        )
        saved = os.environ['PATH']
        os.environ['PATH'] = env['PATH']
        try:
            inbox.collect([REPO, 'other/app'], env=env, now=datetime(2026, 11, 25, tzinfo=UTC))
        finally:
            os.environ['PATH'] = saved
        self.assertEqual(record.read_text().split(), ['acme-token', 'acme-token', 'mine', 'mine'])


if __name__ == '__main__':
    unittest.main()
