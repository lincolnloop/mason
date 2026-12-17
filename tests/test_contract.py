"""mason only adds to what packs depend on, from 0.10 until the next major release (docs/packs.md
§9.2). `contract-0.10.json` is that contract as 0.10 shipped it; a release may add to it, and
these tests fail when one takes something away. Removing something is a deprecation first: keep
it working, say so in the changelog, and remove it in the next major release, with a new file."""

import json
import re
import unittest

from artifacts import api, kv, stored

from . import ROOT
from .contract import current

PROMISED = json.loads((ROOT / 'tests' / 'contract-0.10.json').read_text(encoding='utf-8'))


class ContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = current()

    def test_the_api_keeps_every_name(self) -> None:
        self.assertEqual(sorted(set(PROMISED['api']) - set(self.now['api'])), [])

    def test_declarations_keep_every_field(self) -> None:
        for name, fields in PROMISED['declarations'].items():
            with self.subTest(declaration=name):
                self.assertEqual([f for f in fields if f not in self.now['declarations'][name]], [])

    def test_what_the_api_returns_keeps_every_field(self) -> None:
        for name, fields in PROMISED['returned'].items():
            with self.subTest(returned=name):
                self.assertEqual([f for f in fields if f not in self.now['returned'][name]], [])

    def test_functions_keep_their_parameters(self) -> None:
        for name, parameters in PROMISED['functions'].items():
            now = self.now['functions'][name]
            names = [p.rstrip('=') for p in now]
            with self.subTest(function=name):
                for parameter in parameters:
                    self.assertIn(parameter.rstrip('='), names, 'removed or renamed')
                    if parameter.endswith('='):
                        self.assertIn(parameter, now, 'an optional parameter became required')
                added = [p for p in now if p.rstrip('=') not in {q.rstrip('=') for q in parameters}]
                self.assertEqual(
                    [p for p in added if not p.endswith('=')], [], 'a new one is required'
                )
                # Positional order is kept for those a pack may pass by position.
                kept = [p.rstrip('=') for p in parameters]
                self.assertEqual([n for n in names if n in kept], kept, 'reordered')

    def test_setting_types_are_kept(self) -> None:
        self.assertEqual(
            sorted(set(PROMISED['setting_types']) - set(self.now['setting_types'])), []
        )

    def test_the_store_keeps_its_methods(self) -> None:
        for method in PROMISED['stored_result']:
            self.assertTrue(
                hasattr(stored.StoredResult, method) or method in self.now['stored_result'], method
            )
        for method in PROMISED['key_value_store']:
            self.assertTrue(callable(getattr(kv.Store, method, None)), method)

    def test_limits_are_only_widened(self) -> None:
        for name, value in PROMISED['limits'].items():
            with self.subTest(limit=name):
                self.assertGreaterEqual(self.now['limits'][name], value)

    def test_commands_keep_every_option(self) -> None:
        for name, options in PROMISED['commands'].items():
            with self.subTest(command=name):
                self.assertIn(name, self.now['commands'])
                self.assertEqual([o for o in options if o not in self.now['commands'][name]], [])

    def test_the_pack_guide_lists_every_name(self) -> None:
        text = (ROOT / 'docs' / 'packs.md').read_text(encoding='utf-8')
        section = text[text.index('## 9. What a pack may use') :]
        for name in api.__all__:
            with self.subTest(name=name):
                self.assertRegex(section, rf'`{re.escape(name)}`')


if __name__ == '__main__':
    unittest.main()
