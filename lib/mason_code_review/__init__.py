"""The code review pack: the workflows that review a project's pull requests and judge how the
reviews were received, with the code they need.

- `code-review` reviews one pull request against the project's rules, as `review/1`, which
  mason posts with its `review` target;
- `code-review-retrospective` collects what people did with each finding
  (`review-outcomes/1`) and proposes changes to the review.

`review/1` stays mason's: it is the contract of the `review` target, as `change/1` is of the
`pull-request` target. mason adds the pack's commands and schema to its own (artifacts/packs.py).
"""

from pathlib import Path

from artifacts.packs import Pack

from . import cli, review_outcomes

PACK = Pack(
    name='code-review',
    requires='>=0.9,<0.10',
    skills=('code-review', 'code-review-retrospective'),
    schemas={review_outcomes.SCHEMA: review_outcomes.validate},
    schema_pages=Path(__file__).resolve().parent / 'schemas',
    commands=cli.register,
)
