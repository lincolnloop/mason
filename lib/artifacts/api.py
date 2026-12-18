"""What a pack may use of mason: this module, and nothing else (docs/packs.md §9).

Everything else in mason may change in any release. What is here changes only in a release that
says so in its changelog, and a pack states the mason versions it works with in its `Pack`'s
`requires`. A test keeps mason's own packs to this module.
"""

from .checker import ENVELOPE_FIELDS, SHA_PATTERN, Checker, check_envelope
from .collect import CollectError, gh, workflow_prs
from .command import PROJECT_HELP, Refused, period, project_dir, store_name
from .command import load as load_artifacts
from .command import read as read_input
from .diff import HUNK_HEADER
from .diff import annotate as annotate_diff
from .diff import scan as scan_diff
from .keep import MANIFEST as RESULT_MANIFEST
from .kv import MAX_KEYS as KV_MAX_KEYS
from .kv import MAX_VALUE as KV_MAX_VALUE
from .kv import KVError
from .kv import Store as KeyValueStore
from .kv import store as key_value_store
from .packs import ChangeTerms, DetectTerms, FindingTerms, Pack
from .posts import artifacts as posted_artifacts
from .posts import attach as attach_posts
from .posts import is_masons as is_masons_post
from .posts import of as artifacts_in
from .posts import record as run_record_line
from .pr_records import PR_FIELDS, PR_STATES, in_period, pr_record
from .pr_records import parse as parse_time
from .pr_records import stamp as time_stamp
from .project import ConfigError
from .project import load as project_settings
from .project import require as require_settings
from .project import resolve as resolve_project
from .render import SEVERITY_ORDER as REVIEW_SEVERITIES
from .render import findings_section, period_name, pr_outcome, run_line
from .render import is_inline as review_is_inline
from .run import ID_PATTERN as RUN_ID_PATTERN
from .run import published
from .runner import SESSION_COMMANDS
from .secrets import SecretError, secret
from .stored import ResultError, StoredResult, latest_result, stored_result, stored_results


def validate(artifact: object, diff_text: str | None = None) -> list[str]:
    """Every error in an artifact of any schema, mason's or a pack's; empty when it is valid."""
    from . import validate as everything

    return everything(artifact, diff_text)


__all__ = [
    # Declaring a pack, what it adds to finding/2 and change/2, and what it detects
    'ChangeTerms',
    'DetectTerms',
    'FindingTerms',
    'Pack',
    # Commands: an input problem, a project argument, the files a command reads
    'PROJECT_HELP',
    'Refused',
    'load_artifacts',
    'period',
    'project_dir',
    'read_input',
    'store_name',
    # Schemas
    'Checker',
    'ENVELOPE_FIELDS',
    'RUN_ID_PATTERN',
    'SHA_PATTERN',
    'check_envelope',
    'validate',
    # A project's settings
    'ConfigError',
    'project_settings',
    'require_settings',
    'resolve_project',
    # GitHub, and what mason published there
    'CollectError',
    'PR_FIELDS',
    'PR_STATES',
    'artifacts_in',
    'attach_posts',
    'gh',
    'in_period',
    'is_masons_post',
    'posted_artifacts',
    'pr_record',
    'run_record_line',
    'workflow_prs',
    # Runs
    'published',
    # The mason commands an unattended session may run besides its own pack's
    'SESSION_COMMANDS',
    # The store: reading what runs kept, and keeping a result (`<run>/result.json`)
    'RESULT_MANIFEST',
    'ResultError',
    'StoredResult',
    'latest_result',
    'stored_result',
    'stored_results',
    # A pack's secrets, fetched where they are kept (docs/packs.md §9.3)
    'SecretError',
    'secret',
    # The store: what a pack keeps for itself
    'KVError',
    'KV_MAX_KEYS',
    'KV_MAX_VALUE',
    'KeyValueStore',
    'key_value_store',
    # Times, as artifacts write them
    'parse_time',
    'time_stamp',
    # The review target's diff coordinates
    'HUNK_HEADER',
    'REVIEW_SEVERITIES',
    'annotate_diff',
    'review_is_inline',
    'scan_diff',
    # mason's look, shared by everything it writes for people
    'findings_section',
    'period_name',
    'pr_outcome',
    'run_line',
]
