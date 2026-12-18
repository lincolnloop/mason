import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from artifacts import detect, paths, project, skills

from . import ROOT

EXAMPLE = ROOT / 'mason.toml.example'
SCRIPT = ROOT / 'bin' / 'artifact'


def example(**overrides: object) -> dict:
    base = tomllib.loads(EXAMPLE.read_text(encoding='utf-8'))
    base.pop('version')  # read_file checks it and removes it before the contents are checked
    for key, value in overrides.items():
        if value is ...:
            base.pop(key)
        else:
            base[key] = value
    return base


class FileCheckTests(unittest.TestCase):
    def test_example_states_the_current_version(self) -> None:
        text = EXAMPLE.read_text(encoding='utf-8')
        self.assertEqual(tomllib.loads(text)['version'], project.CONFIG_VERSION)

    def test_example_is_complete(self) -> None:
        self.assertEqual(project.check(example(), tuple(project.SECTIONS)), [])

    def test_the_group_example_is_read_as_written(self) -> None:
        from artifacts import credentials, paths

        path = paths.group_settings('example-org')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((ROOT / 'group.toml.example').read_text(encoding='utf-8'))
        self.addCleanup(path.unlink)
        credentials.forget()
        identity = credentials.load('example-org/app')
        self.assertEqual(
            (identity.github, identity.git_name), ('gh:example-org-bot', 'mason (example-org)')
        )
        self.assertEqual(
            credentials.publish_folder('example-org'), Path('~/Reports/example-org').expanduser()
        )

    def test_every_section_is_optional_in_the_file(self) -> None:
        self.assertEqual(project.check({}), [])
        self.assertEqual(project.check({'limits': {'open_agent_prs': 5}}), [])

    def test_unknown_keys_and_sections(self) -> None:
        errors = project.check(example(deploy={}, limits={'open_agent_prs': 3, 'max_prs': 1}))
        self.assertTrue(any(e.startswith('$.limits.max_prs: is not a known field') for e in errors))
        # A section for no installed workflow isn't an error: uninstalling one mustn't break the
        # file. resolve() notes it instead.
        self.assertFalse(any(e.startswith('$.deploy') for e in errors))

    def test_a_secret_setting_names_where_it_is(self) -> None:
        sections = {'acme': skills.parse_settings("[token]\ntype = 'secret'\n")}
        good = 'cmd:secret-tool lookup service acme'
        self.assertEqual(project.check({'acme': {'token': good}}, (), sections), [])
        # A variable is in every session's reach, so it never holds a secret mason hands on.
        (error,) = project.check({'acme': {'token': 'env:ACME_TOKEN'}}, (), sections)
        self.assertIn('env: is no longer read', error)
        pasted = 'ghp_s3cr3tPastedWhereItsReferenceBelongs'
        errors = project.check({'acme': {'token': pasted}}, (), sections)
        self.assertEqual(len(errors), 1)
        self.assertIn('$.acme.token: a secret is named as', errors[0])
        self.assertNotIn(pasted, errors[0])  # the error never repeats what was written

    def test_types(self) -> None:
        errors = project.check({'limits': {'open_agent_prs': '3'}, 'verify': {'exclusive': 'yes'}})
        self.assertIn('$.limits.open_agent_prs: must be an integer, got string', errors)
        self.assertIn('$.verify.exclusive: must be true or false, got string', errors)

    def test_pip_needs_a_compile_command_once_required(self) -> None:
        upgrades = {'pip_requirements': ['requirements/base.txt'], 'pip_sources': []}
        upgrades['npm_projects'] = []
        config = example(**{'dependency-upgrades': upgrades})
        self.assertEqual(project.check(config), [])
        self.assertIn(
            '$.dependency-upgrades.pip_compile: is required with pip_requirements',
            project.check(config, ('dependency-upgrades',)),
        )


class RemoteTests(unittest.TestCase):
    def test_remote_urls(self) -> None:
        for url in (
            'git@github.com:owner/repo.git',
            'https://github.com/owner/repo',
            'https://github.com/owner/repo.git',
            'ssh://git@github.com/owner/repo.git',
        ):
            match = detect.GITHUB_REMOTE.match(url)
            self.assertIsNotNone(match, url)
            self.assertEqual(match.group(1), 'owner/repo', url)
        self.assertIsNone(detect.GITHUB_REMOTE.match('git@gitlab.com:owner/repo.git'))


class ResolveTests(unittest.TestCase):
    """A real git repository with no configuration file."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        self.git('init', '-q', '-b', 'trunk')
        self.git('remote', 'add', 'origin', 'git@github.com:owner/repo.git')
        self.write('README.md', '# Repo\n')
        self.write('docs/README.md', '# Docs\n')
        self.write('.github/workflows/test.yml', 'on: pull_request\n')
        self.write('.gitignore', '.env\n')
        self.write('.env', 'SECRET=\n')
        self.git('add', '-f', '.', ':!.env')
        self.git('commit', '-q', '-m', 'base')
        self.git('update-ref', 'refs/remotes/origin/trunk', 'HEAD')
        self.git('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/trunk')

    def tearDown(self) -> None:
        self._tmp.cleanup()
        shutil.rmtree(paths.config_home(), ignore_errors=True)

    def settings(self, text: str) -> Path:
        """Write the developer's settings file for owner/repo."""
        path = paths.settings('owner/repo')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def git(self, *args: str) -> None:
        identity = ['-c', 'user.name=t', '-c', 'user.email=t@example.com']
        subprocess.run(['git', '-C', str(self.repo), *identity, *args], check=True)

    def write(self, name: str, text: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def test_detects_the_engines_values_and_each_packs(self) -> None:
        config = project.load(self.repo, 'example-report')
        self.assertEqual(config['repo'], {'name': 'owner/repo', 'main_branch': 'trunk'})
        self.assertEqual(config['verify']['worktree_copy'], ['.env'])
        self.assertTrue(config['verify']['exclusive'])
        self.assertTrue(config['verify']['ci'])
        self.assertEqual(config['example-report']['readmes'], ['README.md', 'docs/README.md'])
        resolved = project.resolve(self.repo)
        self.assertEqual(
            resolved.sources[('example-report', 'readmes')], 'detected: tracked README.md files'
        )
        self.assertIn('example.readmes', project.detectors())
        self.assertIn('conventions', project.detectors())

    def test_a_packs_notes_and_failures_are_noted_not_fatal(self) -> None:
        self.write('docs/index.rst', 'Docs\n')
        self.write('BROKEN', '')
        self.git('add', 'docs/index.rst', 'BROKEN')
        resolved = project.resolve(self.repo)
        self.assertEqual(
            resolved.notes, ["the example pack's detection failed: OSError: a detector that fails"]
        )
        self.assertEqual(resolved.sources[('example-report', 'readmes')], 'default')
        self.git('rm', '-q', '-f', 'BROKEN')
        self.assertEqual(
            project.resolve(self.repo).notes, ['docs/index.rst: not read; only README.md is']
        )

    def test_no_ci(self) -> None:
        self.git('rm', '-q', '.github/workflows/test.yml')
        resolved = project.resolve(self.repo)
        self.assertFalse(resolved.config['verify']['ci'])
        self.assertEqual(resolved.sources[('verify', 'ci')], 'default')

    def test_sources(self) -> None:
        resolved = project.resolve(self.repo)
        self.assertEqual(resolved.sources[('limits', 'open_agent_prs')], 'default')
        self.assertTrue(resolved.sources[('repo', 'name')].startswith('detected: '))
        self.assertFalse(resolved.file_exists)

    def test_file_wins_key_by_key(self) -> None:
        self.settings(
            'version = 2\n[limits]\nopen_agent_prs = 1\n\n[example-report]\nreadmes = []\n',
        )
        resolved = project.resolve(self.repo)
        self.assertEqual(resolved.config['limits'], {'open_agent_prs': 1, 'stale_after_days': 14})
        self.assertEqual(resolved.sources[('limits', 'open_agent_prs')], 'file')
        self.assertEqual(resolved.sources[('repo', 'name')], 'detected: the origin remote')
        # An empty list turns detection off.
        self.assertEqual(resolved.config['example-report']['readmes'], [])

    def test_a_bad_file_is_still_an_error(self) -> None:
        self.settings('version = 2\n[limits]\nopen_agnet_prs = 1\n')
        with self.assertRaisesRegex(project.ConfigError, 'open_agnet_prs: is not a known field'):
            project.resolve(self.repo)

    def test_undetectable_values_name_the_key(self) -> None:
        self.git('remote', 'set-url', 'origin', 'git@gitlab.com:owner/repo.git')
        with self.assertRaisesRegex(project.ConfigError, r'\$\.repo\.name: is required'):
            project.load(self.repo)

    def test_unknown_section(self) -> None:
        with self.assertRaisesRegex(project.ConfigError, r'no such section \[deploy\]'):
            project.load(self.repo, 'deploy')

    def test_one_of_says_what_wasnt_found(self) -> None:
        # The dependabot pack isn't installed, so nothing detects what dependency-upgrades needs.
        with self.assertRaisesRegex(project.ConfigError, 'found no compiled requirements'):
            project.load(self.repo, 'dependency-upgrades')

    def test_a_refusal_carries_the_packs_notes(self) -> None:
        self.write('docs/index.rst', 'Docs\n')
        self.git('add', 'docs/index.rst')
        with self.assertRaisesRegex(project.ConfigError, 'Note: docs/index.rst: not read'):
            project.load(self.repo, 'dependency-upgrades')

    def test_toml_is_a_valid_starting_file(self) -> None:
        self.settings('version = 2\n[limits]\nopen_agent_prs = 1\n')
        text = project.to_toml(project.resolve(self.repo))
        self.assertIn('# stale_after_days = 14', text)
        parsed = tomllib.loads(text)
        self.assertEqual(parsed['limits'], {'open_agent_prs': 1})
        self.assertEqual(parsed['version'], project.CONFIG_VERSION)
        uncommented = text.replace('# readmes = ', 'readmes = ')
        self.assertEqual(
            tomllib.loads(uncommented)['example-report']['readmes'],
            ['README.md', 'docs/README.md'],
        )
        # The starting file it prints is itself a valid file.
        self.settings(text)
        project.resolve(self.repo)

    def test_a_file_without_a_version_is_refused(self) -> None:
        self.settings('[limits]\nopen_agent_prs = 1\n')
        with self.assertRaisesRegex(project.ConfigError, 'has no `version`.*Set `version = 2`'):
            project.resolve(self.repo)

    def test_an_unknown_version_is_refused(self) -> None:
        for value in ('3', "'2'", '0'):
            self.settings(f'version = {value}\n')
            with self.assertRaisesRegex(project.ConfigError, 'this mason reads version 2'):
                project.resolve(self.repo)
        # Version 1 kept [credentials] in the project's file: the upgrade says where it goes now.
        self.settings('version = 1\n')
        with self.assertRaisesRegex(project.ConfigError, 'groups/<group>.toml'):
            project.resolve(self.repo)

    def test_settings_are_the_developers_not_the_projects(self) -> None:
        path = self.settings('version = 2\n[limits]\nopen_agent_prs = 2\n')
        self.assertEqual(path, paths.config_home() / 'projects' / 'owner' / 'repo.toml')
        resolved = project.resolve(self.repo)
        self.assertEqual(resolved.config['limits']['open_agent_prs'], 2)
        self.assertEqual(resolved.file_path, path)
        self.assertEqual(resolved.notes, [])

    def test_nothing_in_the_project_is_read_as_settings(self) -> None:
        self.write('mason.toml', 'version = 2\n[limits]\nopen_agent_prs = 2\n')
        self.write('.agents/automation.toml', 'nonsense')
        resolved = project.resolve(self.repo)
        self.assertFalse(resolved.file_exists)
        self.assertNotEqual(resolved.config['limits']['open_agent_prs'], 2)
        self.assertEqual(resolved.notes, [])

    def test_settings_follow_the_repository_not_the_checkout(self) -> None:
        self.settings('version = 2\n[limits]\nopen_agent_prs = 2\n')
        self.git('remote', 'set-url', 'origin', 'git@github.com:owner/other.git')
        self.assertFalse(project.resolve(self.repo).file_exists)

    def test_a_section_for_no_installed_workflow_is_noted(self) -> None:
        self.settings('version = 2\n[billing-reconcile]\nperiod = 3\n')
        resolved = project.resolve(self.repo)
        self.assertIn(
            '[billing-reconcile] is for no installed workflow, so it is not read', resolved.notes
        )
        self.assertNotIn('billing-reconcile', resolved.config)

    def test_choices_and_required_with_come_from_the_skill(self) -> None:
        errors = project.check({'code-review': {'inline': 'some'}})
        self.assertIn('$.code-review.inline: must be one of none, suggestions, all', errors)
        errors = project.check(
            {'dependency-upgrades': {'pip_requirements': ['r.txt']}}, ('dependency-upgrades',)
        )
        self.assertIn(
            '$.dependency-upgrades.pip_compile: is required with pip_requirements', errors
        )

    def test_conventions_document_is_detected(self) -> None:
        self.assertEqual(project.resolve(self.repo).config['code-review']['conventions'], [])
        self.write('docs/conventions.md', '# Conventions\n')
        self.git('add', 'docs/conventions.md')
        resolved = project.resolve(self.repo)
        self.assertEqual(resolved.config['code-review']['conventions'], ['docs/conventions.md'])
        self.assertTrue(resolved.sources[('code-review', 'conventions')].startswith('detected: '))

    def test_cli(self) -> None:
        command = [sys.executable, '-I', str(SCRIPT), 'config', str(self.repo)]
        result = subprocess.run(
            [*command, '--section', 'example-report'],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        expected = {
            'repo',
            'limits',
            'verify',
            'example-report',
            'sources',
            'notes',
            'settings',
            'project',
        }
        self.assertEqual(set(output), expected)
        self.assertEqual(output['project'], 'owner/repo')
        self.assertEqual(output['sources']['limits.open_agent_prs'], 'default')
        # A setting a skill reads from another workflow's section: ask for both.
        both = subprocess.run(
            [*command, '--section', 'dependency-report', '--section', 'dependency-retrospective'],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        self.assertEqual(both.returncode, 0, both.stderr)
        targets = json.loads(both.stdout)['dependency-retrospective']
        self.assertIn('fix_within_days_critical', targets)
        self.assertIn('dependency-report', json.loads(both.stdout))
        bad = subprocess.run(
            [*command, '--section', 'dependency-report', '--section', 'nope'],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        self.assertEqual(bad.returncode, 1)
        self.assertIn('no such section [nope]', bad.stderr)
        self.assertEqual(
            output['settings'],
            {'path': str(paths.settings('owner/repo')), 'exists': False},
        )


if __name__ == '__main__':
    unittest.main()
