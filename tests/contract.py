"""What mason promises packs from 0.10 (docs/packs.md §9.2), read from the code, so a test can
check that a release only adds to it."""

import argparse
import dataclasses
from typing import Any

from artifacts import api, cli, kv, packs, stored

DECLARATIONS = (packs.Pack, packs.FindingTerms, packs.ChangeTerms, packs.DetectTerms)


def _options(parser: argparse.ArgumentParser) -> list[str]:
    found: list[str] = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                found += [f'{name} {option}' for option in _options(sub)] or [name]
        elif action.option_strings:
            found += [o for o in action.option_strings if o.startswith('--') and o != '--help']
        elif action.dest != 'help':
            found.append(f'<{action.dest}>')
    return found


def current() -> dict[str, Any]:
    _, commands = cli.engine_parser()
    return {
        'api': sorted(api.__all__),
        'declarations': {c.__name__: [f.name for f in dataclasses.fields(c)] for c in DECLARATIONS},
        'stored_result': [
            f.name for f in dataclasses.fields(stored.StoredResult) if not f.name.startswith('_')
        ]
        + ['artifacts', 'file'],
        'key_value_store': ['delete', 'entries', 'get', 'keys', 'set'],
        'limits': {
            'kv_max_value': kv.MAX_VALUE,
            'kv_max_keys': kv.MAX_KEYS,
            'kv_max_key': kv.MAX_KEY,
        },
        'commands': {name: sorted(set(_options(sub))) for name, sub in commands.choices.items()},
    }


if __name__ == '__main__':
    import json
    import sys

    sys.stdout.write(json.dumps(current(), indent=1, sort_keys=True) + '\n')
