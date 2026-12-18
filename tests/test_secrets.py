import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from artifacts import api, secrets


class SecretTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def script(self, body: str) -> Path:
        path = self.tmp / 'print-secret'
        path.write_text(f'#!/bin/sh\n{body}\n')
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def test_from_a_command(self) -> None:
        path = self.script('echo "s3cret with spaces"')
        self.assertEqual(secrets.secret(f'cmd:{path}'), 's3cret with spaces')
        # Arguments are split as a shell would, but no shell runs: `;` is just an argument.
        echo = self.script('printf "%s|" "$@"')
        self.assertEqual(secrets.secret(f"cmd:{echo} 'a b' c; rm -rf x"), 'a b|c;|rm|-rf|x|')

    def test_never_from_the_environment(self) -> None:
        # A variable in mason's environment is in every session's: env: is refused.
        self.assertIn('env: is no longer read', secrets.check('env:TOKEN') or '')
        with self.assertRaisesRegex(secrets.SecretError, 'env: is no longer read'):
            secrets.secret('env:TOKEN', {'TOKEN': 'abc'})

    def test_a_failure_never_says_the_secret(self) -> None:
        for body, said in (
            ('echo leaked; echo also-leaked >&2; exit 4', 'failed with status 4'),
            ('true', 'printed nothing'),
            ('echo "   "', 'printed nothing'),
        ):
            with self.subTest(body=body):
                with self.assertRaisesRegex(secrets.SecretError, said) as found:
                    secrets.secret(f'cmd:{self.script(body)}')
                self.assertNotIn('leaked', str(found.exception))

    def test_a_command_that_is_missing_or_hangs(self) -> None:
        with self.assertRaisesRegex(secrets.SecretError, 'not installed or not on the PATH'):
            secrets.secret('cmd:no-such-secret-command-here x')

        def hangs(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, kwargs['timeout'])

        with self.assertRaisesRegex(secrets.SecretError, 'longer than 30s: is the keyring'):
            secrets.secret('cmd:secret-tool lookup service x', run=hangs)

    def test_malformed_references(self) -> None:
        for bad in ('', 'token', 'vault:x', 'cmd:', 'cmd:   ', 'env:', 'env:A-B', "cmd:'open", 3):
            with self.subTest(reference=bad):
                self.assertIsNotNone(secrets.check(bad))
                with self.assertRaises(secrets.SecretError):
                    secrets.secret(bad)  # type: ignore[arg-type]
        # What was written may be the secret itself, so a problem never repeats it.
        for pasted in ('ghp_s3cr3t', 'env:sk-live-s3cr3t', 'vault:s3cr3t'):
            self.assertNotIn('s3cr3t', secrets.check(pasted) or 'well formed?')
            with self.assertRaises(secrets.SecretError) as said:
                secrets.secret(pasted)
            self.assertNotIn('s3cr3t', str(said.exception))
        self.assertIsNone(secrets.check('cmd:pass show sentry'))

    def test_the_api_offers_it(self) -> None:
        self.assertIs(api.secret, secrets.secret)
        self.assertIs(api.SecretError, secrets.SecretError)


if __name__ == '__main__':
    unittest.main()
