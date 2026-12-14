# `result/1`

What a run leaves for mason to keep: `<run>/result.json`, beside `run.json`. A skill decides
what its result says; saving it is mason's (`docs/workflows.md` §6.2). So a skill writes this
manifest instead of calling `mason save-result`, and `mason keep <run>`, or `mason run-end <run>
--outcome done`, which every workflow skill calls on every path out, saves it as mason's copy
and publishes it where the project's settings say: at once when the run is unattended, and,
interactively, only with `--publish`, once the person has confirmed. Keeping never depends on
publishing: a publish that fails leaves the result kept, and `mason inbox` lists it until a
publish to that target succeeds.

```json
{
  "schema": "result/1",
  "key": "2026-11",
  "title": "Dependency assessment: November 2026",
  "body": "body.md",
  "comment": "comment.md",
  "files": ["assessment.json", "findings/*.json"]
}
```

| Field | Meaning |
|---|---|
| `schema` | `result/1`. |
| `key` | What names the result: for a scheduled workflow, its period (`2026-11`, `2026-W47`); otherwise what the workflow chooses. Letters, digits, `.`, `_` and `-`. A later result with the same key keeps the earlier one as a previous version. |
| `title` | Its title wherever it is published. |
| `body` | Optional: the markdown file to publish, relative to the run directory. A result without one holds data only: it is kept, and a target that publishes a body refuses it. A result has a body, data files, or both. |
| `comment` | Optional: what changed since the last version. An issue already open under the title gets the new body and this comment. |
| `files` | The result's data files, relative to the run directory; a glob (`findings/*.json`) may match none. Every JSON artifact in them is validated before anything is saved. |
| `category` | Optional: the label this result is listed under (`mason results --category`), over the workflow's own. Lowercase letters, digits and `-`. |
| `tags` | Optional: words a later search would use. Kept with a note. |
| `as` | Optional: `result` (the default), or `note`. |

With `"as": "note"`, the result is saved as a note (`mason note`), with status `proposed`: an
analysis started by mason, such as the `assessment` workflow's (`docs/workflows.md` §9.2). A
note has a title and a body only, and mason makes its key from the date and the title, so it
takes no `key`, `files` or `comment`:

```json
{
  "schema": "result/1",
  "as": "note",
  "title": "Django 6 readiness",
  "body": "note.md",
  "category": "dependencies",
  "tags": ["django"]
}
```

The file may also hold a list of these, for a run that makes several results, such as a backfill
of several months. No path may leave the run directory.

A workflow declares what its result holds in its skill, `mason-produces: 'assessment/1,
finding/1'`: the first schema must be among the files, and the others may be. A workflow that
declares it, and ends `done` without leaving a result, is refused: it ends `nothing_to_do` or
`failed` instead. Keeping is recorded in `<run>/result.kept.json`, so a result kept with `mason
keep` during the run (to link its published issue from a PR) isn't saved again at its end.
