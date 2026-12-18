import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'lib'))

# mason keeps settings, run state, clones and skills in the developer's home directory
# (paths.py). Tests must never read or write the real ones, so every XDG base directory mason uses
# points into one temporary directory for the whole run, subprocesses included. A new directory
# in paths.py needs its variable here.
HOME = Path(tempfile.mkdtemp(prefix='mason-tests-'))
atexit.register(shutil.rmtree, HOME, ignore_errors=True)
for variable, sub in (
    ('XDG_CONFIG_HOME', 'config'),
    ('XDG_STATE_HOME', 'state'),
    ('XDG_CACHE_HOME', 'cache'),
    ('XDG_DATA_HOME', 'data'),
):
    os.environ[variable] = str(HOME / sub)
# The store follows XDG_DATA_HOME unless this moves it: never the developer's own.
os.environ.pop('MASON_RESULTS_HOME', None)
# Skills installed with --global live under HOME (~/.claude/skills), so HOME is the same directory.
os.environ['HOME'] = str(HOME)
# The workflows are whatever workflow skills are installed; in the tests, this checkout's, and
# stand-ins for the packs' (tests/skills), whose metadata the tests rely on.
os.environ['MASON_SKILLS_PATH'] = os.pathsep.join(
    [str(ROOT / 'skills'), str(ROOT / 'tests' / 'skills')]
)
# mason clones, fetches and pushes over HTTPS as the project's identity. No test reaches GitHub:
# git is pointed at a directory that doesn't exist instead, unless a test stands in a local
# repository for one (test_projects.github_stand_in).
_GITCONFIG = HOME / 'gitconfig'
_GITCONFIG.write_text(
    f'[url "{(HOME / "no-github").as_uri()}/"]\n\tinsteadOf = https://github.com/\n',
    encoding='utf-8',
)
os.environ['GIT_CONFIG_GLOBAL'] = str(_GITCONFIG)
os.environ['GIT_CONFIG_NOSYSTEM'] = '1'
# Nor through gh: a gh that only fails comes first on the PATH, unless a test puts its own stand-in
# before it.
_BIN = HOME / 'bin'
_BIN.mkdir()
(_BIN / 'gh').write_text('#!/bin/sh\necho "gh: no GitHub in the tests" >&2\nexit 1\n')
(_BIN / 'gh').chmod(0o755)
os.environ['PATH'] = f'{_BIN}{os.pathsep}{os.environ.get("PATH", "")}'
