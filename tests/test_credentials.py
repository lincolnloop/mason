import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from artifacts import credentials, inbox, paths, project

from .identity import give

REPO = 'acme/app'


class Clean(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        credentials.forget()

    def tearDown(self) -> None:
        self._tmp.cleanup()
        shutil.rmtree(paths.config_home(), ignore_errors=True)
        credentials.forget()

    def write(self, path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def script(self, name: str, body: str) -> Path:
        """An executable that does `body` (shell), to name as a `cmd:` secret."""
        path = self.write(self.tmp / name, f'#!/bin/sh\n{body}\n')
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def group(self, text: str, group: str = 'acme') -> Path:
        credentials.forget()
        return self.write(paths.group_settings(group), text)


class ReadTests(Clean):
    def test_check(self) -> None:
        self.assertEqual(credentials.check({'github': 'gh:bot', 'git_name': 'mason'}), [])
        self.assertEqual(
            credentials.check({'github': 'vault:x', 'token': 'y', 'host': 3}),
            [
                'token: is not a known field',
                'host: must be a string',
                "github: is 'gh:<account>' or 'cmd:<command that prints a token>'",
            ],
        )
        self.assertEqual(credentials.check('x'), ['must be a table'])
        self.assertIn('github: is required', credentials.check({'git_name': 'mason'})[0])
        self.assertEqual(credentials.check({'github': 'cmd:secret-tool lookup service gh'}), [])
        # A variable is in every session's reach: never a source.
        self.assertEqual(len(credentials.check({'github': 'env:ACME_TOKEN'})), 1)

    def test_only_the_group_names_an_identity(self) -> None:
        # A project's file holds none, so copying one carries no identity across groups.
        self.assertIn(
            "$.credentials: is the group's, not the project's: move it to "
            '~/.config/mason/groups/<group>.toml',
            project.check({'credentials': {'github': 'gh:bot'}}),
        )
        self.group(
            "[credentials]\ngithub = 'gh:acme-bot'\ngit_name = 'acme bot'\n"
            "git_email = 'bot@acme.example'\nhost = 'gh.acme.example'\n"
        )
        found = credentials.load(REPO)
        self.assertEqual(
            (found.github, found.host, found.git_name, found.group),
            ('gh:acme-bot', 'gh.acme.example', 'acme bot', 'acme'),
        )
        self.assertIn('gh:acme-bot on gh.acme.example (', found.describe())
        self.assertIn('commits as acme bot <bot@acme.example>', found.describe())

    def test_a_group_without_one_is_refused(self) -> None:
        # Never whichever account gh last used.
        with self.assertRaisesRegex(credentials.CredentialError, 'no GitHub identity for group'):
            credentials.load(REPO)
        self.group("[publish]\nfolder = '~/Reports/acme'\n")
        with self.assertRaisesRegex(credentials.CredentialError, 'no GitHub identity for group'):
            credentials.load(REPO)

    def test_a_malformed_group_file_is_refused(self) -> None:
        for text, said in (
            ('[credentials\n', 'is not valid TOML'),
            ("[credentials]\ngithub = 'env:X'\n", 'github:'),
            ("[workflows]\nenabled = []\n[credentials]\ngithub = 'gh:x'\n", 'not a known section'),
            ("[credentials]\ngithub = 'gh:x'\n[publish]\nwhere = 'x'\n", 'not a known field'),
            ("credentials = 'gh:x'\n", 'must be a table'),
        ):
            with self.subTest(text=text):
                self.group(text)
                with self.assertRaisesRegex(credentials.CredentialError, said):
                    credentials.load(REPO)

    def test_the_publish_folder(self) -> None:
        self.assertIsNone(credentials.publish_folder('acme'))
        self.group("[credentials]\ngithub = 'gh:x'\n[publish]\nfolder = '~/Reports/acme'\n")
        self.assertEqual(credentials.publish_folder('acme'), Path('~/Reports/acme').expanduser())


class EnvironmentTests(Clean):
    def test_only_the_identity_is_used(self) -> None:
        self.group(
            "[credentials]\ngithub = 'cmd:echo acme-token'\ngit_name = 'acme bot'\n"
            "git_email = 'bot@acme.example'\n"
        )
        base = {'PATH': '/bin', 'GH_TOKEN': 'mine', 'GITHUB_TOKEN': 'mine'}
        found = credentials.github_env(REPO, base=base)
        self.assertEqual(found['GH_TOKEN'], 'acme-token')
        self.assertNotIn('GITHUB_TOKEN', found)
        self.assertEqual(found['GIT_AUTHOR_NAME'], 'acme bot')
        self.assertEqual(found['GIT_COMMITTER_EMAIL'], 'bot@acme.example')
        # git fetches and pushes with the identity's token, whatever helper the machine has.
        self.assertEqual(found['GIT_CONFIG_VALUE_0'], '')
        self.assertEqual(found['GIT_CONFIG_VALUE_1'], '!gh auth git-credential')
        self.assertEqual(found['GIT_TERMINAL_PROMPT'], '0')

    def test_a_token_from_a_command_never_said(self) -> None:
        bad = self.script('bad', 'echo secret-on-stdout; exit 3')
        self.group(f"[credentials]\ngithub = 'cmd:{bad}'\n")
        with self.assertRaisesRegex(credentials.CredentialError, 'failed with status 3') as said:
            credentials.github_env(REPO, base={})
        self.assertNotIn('secret-on-stdout', str(said.exception))

    def test_a_gh_account_and_a_host(self) -> None:
        self.group("[credentials]\ngithub = 'gh:acme-bot'\nhost = 'gh.acme.example'\n")
        asked = []

        def token(account: str, host: str | None) -> str:
            asked.append((account, host))
            return 'bot-token'

        found = credentials.github_env(REPO, base={}, gh_token=token)
        credentials.github_env(REPO, base={}, gh_token=token)
        # Fetched once in a command, however many calls it makes.
        self.assertEqual(asked, [('acme-bot', 'gh.acme.example')])
        self.assertEqual(
            (found['GH_TOKEN'], found['GH_HOST'], found['GH_ENTERPRISE_TOKEN']),
            ('bot-token', 'gh.acme.example', 'bot-token'),
        )
        self.assertEqual(
            credentials.repo_url('acme/app', 'gh.acme.example'),
            'https://gh.acme.example/acme/app.git',
        )

    def test_the_project_the_command_acts_for(self) -> None:
        with self.assertRaisesRegex(credentials.CredentialError, 'no project to act as'):
            credentials.github_env(base={})
        give('acme')
        credentials.use(REPO)
        self.assertEqual(credentials.current(), REPO)
        self.assertEqual(credentials.github_env(base={})['GH_TOKEN'], 'test-token')

    def test_commit_identity_holds_no_secret(self) -> None:
        self.group("[credentials]\ngithub = 'cmd:echo t'\ngit_name = 'acme bot'\n")
        self.assertEqual(
            credentials.commit_identity(credentials.load(REPO)),
            {'GIT_AUTHOR_NAME': 'acme bot', 'GIT_COMMITTER_NAME': 'acme bot'},
        )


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
            ("[agent]\ntoken = 'env:CLAUDE_TOKEN'\n", 'env: is no longer read'),
            ("agent = 'x'\n", 'must be a table'),
            ('[agent\n', 'config.toml'),
        ):
            with self.subTest(text=text):
                self.config(text)
                with self.assertRaisesRegex(credentials.CredentialError, said):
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
    def test_each_project_is_read_as_its_groups_identity(self) -> None:
        bin_dir = self.tmp / 'bin'
        bin_dir.mkdir()
        record = self.tmp / 'tokens'
        fake = bin_dir / 'gh'
        fake.write_text(f'#!/bin/sh\necho "$GH_TOKEN" >> {record}\necho "[]"\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        give('acme', 'cmd:echo acme-token')
        give('other', 'cmd:echo other-token')
        self.write(paths.settings(REPO), 'version = 2\n')
        self.write(paths.settings('other/app'), 'version = 2\n')
        self.write(paths.settings('lost/app'), 'version = 2\n')
        env = dict(os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}', GH_TOKEN='mine')
        saved = os.environ['PATH']
        os.environ['PATH'] = env['PATH']
        try:
            found = inbox.collect(
                [REPO, 'other/app', 'lost/app'], env=env, now=datetime(2026, 11, 25, tzinfo=UTC)
            )
        finally:
            os.environ['PATH'] = saved
        self.assertEqual(
            record.read_text().split(), ['acme-token', 'acme-token', 'other-token', 'other-token']
        )
        # A project whose group names no identity isn't read as anyone's.
        self.assertIn(
            "can't act as its identity", [i.text for i in found if i.project == 'lost/app']
        )


if __name__ == '__main__':
    unittest.main()
