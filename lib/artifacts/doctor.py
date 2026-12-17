"""Check the bootstrap set before a workflow runs: the tools, the GitHub login, the tokens the
workflow needs, and that this repository's own uv environment is the one running.

Every check is reported, not just the first failure, so one run of `artifact doctor` says
everything that needs fixing. Token values are never read beyond whether they are set.
"""

import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import skills

OK, WARN, FAIL = 'ok', 'warn', 'fail'

Which = Callable[[str], str | None]
# Runs a command and returns (exit status, combined output).
Run = Callable[[Sequence[str]], tuple[int, str]]


@dataclass(frozen=True)
class Tool:
    name: str
    version_args: tuple[str, ...]
    why: str
    # Below this version the tool is reported; None means any version will do.
    minimum: tuple[int, ...] | None = None
    # A missing optional tool is a warning: only some projects or steps need it.
    required: bool = True


TOOLS = (
    Tool('git', ('--version',), 'worktrees, commits, reading pull request heads'),
    Tool('gh', ('--version',), 'everything on GitHub'),
    Tool('uv', ('--version',), "this repository's Python and its locked dependencies"),
    Tool('claude', ('--version',), 'running the workflows'),
    Tool(
        'node',
        ('--version',),
        'npx skills (installing rulesets), and projects with npm dependencies',
        minimum=(22, 20),
        required=False,
    ),
)
# Only for a project that publishes a result as a PDF (`pdf:` targets).
PANDOC = Tool('pandoc', ('--version',), 'pdf: publish targets')
MIN_PYTHON = (3, 12)
# A scheduled run can't use an interactive sign-in, which expires (`claude setup-token`).
CLAUDE_TOKENS = ('CLAUDE_CODE_OAUTH_TOKEN', 'ANTHROPIC_API_KEY')


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str


def _run(command: Sequence[str]) -> tuple[int, str]:
    try:
        result = subprocess.run(
            list(command), capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return result.returncode, (result.stdout + result.stderr).strip()


def parse_version(text: str) -> tuple[int, ...] | None:
    """The first dotted version number in a tool's `--version` output."""
    match = re.search(r'(\d+)\.(\d+)(?:\.(\d+))?', text)
    if not match:
        return None
    return tuple(int(part) for part in match.groups() if part is not None)


def _dotted(version: tuple[int, ...]) -> str:
    return '.'.join(str(part) for part in version)


def check_tool(tool: Tool, which: Which = shutil.which, run: Run = _run) -> Check:
    missing = FAIL if tool.required else WARN
    if which(tool.name) is None:
        return Check(tool.name, missing, f'not found on PATH; needed for {tool.why}')
    status, output = run([tool.name, *tool.version_args])
    first_line = output.splitlines()[0] if output else ''
    if status != 0:
        return Check(tool.name, missing, f'`{tool.name} {" ".join(tool.version_args)}` failed')
    version = parse_version(first_line)
    if tool.minimum is not None and (version is None or version < tool.minimum):
        found = _dotted(version) if version else 'an unknown version'
        return Check(
            tool.name,
            missing,
            f'{found} found; {_dotted(tool.minimum)} or later is needed for {tool.why}',
        )
    return Check(tool.name, OK, first_line)


def check_python(version: tuple[int, ...] | None = None) -> Check:
    version = version or tuple(sys.version_info[:3])
    if version < MIN_PYTHON:
        return Check('python', FAIL, f'{_dotted(version)}; {_dotted(MIN_PYTHON)} or later needed')
    return Check('python', OK, _dotted(version))


def check_command(which: Which = shutil.which) -> Check:
    """That `mason` is on the PATH: the skills call it by name."""
    found = which('mason')
    if found is None:
        return Check(
            'mason',
            FAIL,
            'not on the PATH, and the skills call it by name: install it with '
            '`uv tool install git+https://github.com/<org>/mason@<tag>`, or from a checkout run '
            'the agent inside `uv run`',
        )
    return Check('mason', OK, found)


def check_gh_auth(which: Which = shutil.which, run: Run = _run) -> Check:
    if which('gh') is None:
        return Check('gh auth', FAIL, 'gh is not installed')
    status, _ = run(['gh', 'auth', 'status'])
    if status != 0:
        return Check('gh auth', FAIL, 'not logged in: run `gh auth login`, or set GH_TOKEN')
    return Check('gh auth', OK, 'logged in')


# How long before the agent's sign-in expires `mason doctor` starts warning: long enough to
# sign in again before a weekend's scheduled runs need it.
EXPIRY_WARNING = timedelta(days=3)


def check_claude_auth(
    env: dict[str, str],
    which: Which = shutil.which,
    run: Run = _run,
    now: datetime | None = None,
) -> Check | None:
    """Whether the agent is signed in, and for how long: an interactive sign-in expires, and
    the scheduled runs stop with it. None when there is nothing to check: the agent isn't
    installed (its tool check says so), or a long-lived token is set, which it uses instead."""
    if which('claude') is None or any(env.get(name) for name in CLAUDE_TOKENS):
        return None
    status, output = run(['claude', 'auth', 'status', '--json'])
    try:
        data = json.loads(output) if status == 0 else {}
    except json.JSONDecodeError:
        data = {}
    if not isinstance(data, dict) or not data.get('loggedIn'):
        return Check('claude auth', FAIL, 'not signed in: run `claude auth login`')
    try:
        expires = datetime.fromisoformat(str(data['loginExpiresAt']).replace('Z', '+00:00'))
    except (KeyError, ValueError):
        return Check('claude auth', OK, 'signed in')
    left = expires - (now or datetime.now(UTC))
    when = f'{expires.astimezone():%Y-%m-%d %H:%M}'
    if left <= timedelta(0):
        return Check('claude auth', FAIL, f'the sign-in expired at {when}: run `claude auth login`')
    if left <= EXPIRY_WARNING:
        hours = int(left.total_seconds() // 3600)
        within = f'{hours} hours' if hours < 48 else f'{hours // 24} days'
        return Check(
            'claude auth',
            WARN,
            f'the sign-in expires in {within} ({when}): sign in again (`claude auth login`) '
            'before then, or scheduled runs wait on authentication',
        )
    return Check('claude auth', OK, f'signed in until {when}')


def check_tokens(
    names: Sequence[str], env: dict[str, str], unattended: bool = False
) -> list[Check]:
    checks = [
        Check(name, OK, 'set') if env.get(name) else Check(name, FAIL, 'not set') for name in names
    ]
    if unattended:
        if any(env.get(name) for name in CLAUDE_TOKENS):
            checks.append(Check('claude token', OK, 'set'))
        else:
            checks.append(
                Check(
                    'claude token',
                    WARN,
                    f'none of {", ".join(CLAUDE_TOKENS)} is set: a scheduled run needs a '
                    'long-lived token (`claude setup-token`), since an interactive sign-in '
                    'expires. Keep it in the keyring and name it in config.toml: [agent] token = '
                    "'cmd:<command that prints it>'",
                )
            )
    return checks


def run_checks(
    tokens: Sequence[str],
    env: dict[str, str],
    unattended: bool = False,
    which: Which = shutil.which,
    run: Run = _run,
) -> list[Check]:
    return [
        *(check_tool(tool, which, run) for tool in TOOLS),
        check_python(),
        check_command(which),
        check_gh_auth(which, run),
        *([signed_in] if (signed_in := check_claude_auth(env, which, run)) else []),
        *check_tokens(tokens, env, unattended),
    ]


def render(checks: Sequence[Check]) -> str:
    width = max(len(check.name) for check in checks)
    lines = [f'{check.status:<4}  {check.name:<{width}}  {check.detail}' for check in checks]
    failed = sum(check.status == FAIL for check in checks)
    warned = sum(check.status == WARN for check in checks)
    lines.append(f'{failed} failed, {warned} warnings')
    return '\n'.join(lines) + '\n'


def to_json(checks: Sequence[Check]) -> str:
    """The checks for a script or a pack's tests: `{"ok": bool, "checks": [{"name", "status",
    "detail"}]}`, status 'ok', 'warn' or 'fail' (docs/packs.md §8)."""
    found = [{'name': c.name, 'status': c.status, 'detail': c.detail} for c in checks]
    return json.dumps({'ok': not failed(checks), 'checks': found}, indent=1) + '\n'


def failed(checks: Sequence[Check]) -> bool:
    return any(check.status == FAIL for check in checks)


def check_pack_access(found: Any, directory: Path, project: str) -> list[Check]:
    """What each pack checks it can reach for this project (`Pack.checks`), as checks. A pack
    whose checks raise is a failure, not a crash."""
    checks: list[Check] = []
    for pack in found:
        if pack.checks is None:
            continue
        name = f'pack {pack.name}'
        try:
            results = list(pack.checks(directory, project))
        except Exception as exc:  # a pack's bug mustn't stop doctor
            checks.append(Check(name, FAIL, f'its checks failed: {type(exc).__name__}: {exc}'))
            continue
        if not results:
            checks.append(Check(name, OK, 'nothing to check'))
        for result in results:
            status, detail = (result if isinstance(result, (tuple, list)) and len(result) == 2
                              else ('fail', f'a check returned {result!r}'))  # fmt: skip
            if status not in (OK, WARN, FAIL):
                status, detail = FAIL, f'a check returned status {status!r}: {detail}'
            checks.append(Check(name, status, str(detail)))
    return checks


def check_packs(found: Any, engine: str, commands: Sequence[tuple[str, str]] = ()) -> list[Check]:
    """Each installed pack (packs.py): loaded, its commands added (`commands` holds the ones
    that weren't, by pack), and made for this mason."""
    checks = [Check(f'pack {name}', FAIL, why) for name, why in found.problems]
    failed = dict(commands)
    for pack in found.packs:
        if pack.name in failed:
            checks.append(Check(f'pack {pack.name}', FAIL, failed[pack.name]))
        elif skills.satisfies(engine, pack.requires):
            checks.append(Check(f'pack {pack.name}', OK, f'for mason {pack.requires}'))
        else:
            checks.append(
                Check(
                    f'pack {pack.name}',
                    FAIL,
                    f'needs mason {pack.requires}, this is {engine}: install them from the same '
                    'release',
                )
            )
    return checks


def check_github(
    repo: str, problems: Sequence[str], label_to_create: bool, publishing: bool
) -> list[Check]:
    """What the GitHub login reaches in a project's repository, against what its enabled
    workflows need (`projects.Access.problems`). Its issues and PRs need the `automation` label,
    which `mason project add` creates when the login can."""
    if problems:
        return [Check('github access', FAIL, problem) for problem in problems]
    if label_to_create:
        return [
            Check(
                'github access',
                FAIL,
                f"the `automation` label doesn't exist in {repo}: "
                f'`gh label create automation --repo {repo}`',
            )
        ]
    what = 'can publish to' if publishing else 'its workflows only read'
    return [Check('github access', OK, f'{what} {repo}')]


def check_store(pending: int) -> list[Check]:
    """Whether the store needs `mason migrate`: nothing reads a format a migration replaced."""
    if not pending:
        return []
    return [Check('store', FAIL, f'{pending} artifacts in an old format: run `mason migrate`')]


def check_skills(
    found: Sequence[skills.Skill],
    engine: str,
    workflow: str | None = None,
    unreadable: Sequence[tuple[Path, str]] = (),
    detectors: Collection[str] | None = None,
) -> list[Check]:
    """Each installed workflow skill, and whether it works with this mason (`engine`); and each
    that can't be read. With `detectors`, the detectors installed: a skill whose settings name
    another is warned about, since its pack is missing and those keys must be set by hand."""
    broken = [Check(f'skill {path.parent.name}', FAIL, f'{problem}, in {path.parent.parent}')
              for path, problem in unreadable]  # fmt: skip
    if not found and not broken:
        return [
            Check(
                'skills',
                WARN,
                'no workflow skills installed: `mason skills install <org>/mason@<tag>`',
            )
        ]
    checks = broken
    for skill in found:
        problem = skill.problem(engine)
        detail = problem or f'{skill.version or "no version"}, in {skill.path.parent.parent}'
        status = FAIL if problem else OK
        named = skill.settings.keys.values() if skill.settings else ()
        missing = sorted({s.detect for s in named if s.detect} - set(detectors or ()))
        if detectors is not None and missing and not problem:
            status = WARN
            detail += (
                f'; its settings name detectors no installed pack provides ({", ".join(missing)}):'
                " install the pack, or set those keys in each project's settings"
            )
        checks.append(Check(f'skill {skill.name}', status, detail))
    if workflow and not any(skill.name == workflow for skill in found):
        checks.append(Check(f'skill {workflow}', WARN, 'not installed'))
    return checks
