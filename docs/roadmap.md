---
status: complete
updated: 2026-12-18
---

# Roadmap

mason is complete. What it does is described in `design.md`, `workflows.md` and `packaging.md`,
and what packs can depend on in `packs.md` §9; what was released is in `CHANGELOG.md`, and the
work in progress is recorded in mason's journal. What is left is to release it, use it, and fix
what that use turns up. No new features are planned until then.

## 0.10: the release candidate

Released 2026-12-17, with mason-packs moved to its contract (`packs.md` §9).

## 0.11: the security model

Released 2026-12-18. mason's duties and the environment's are set out in `security.md`: a
session reaches GitHub only through mason and its pack's commands, a project acts only as its
group's identity, and settings that disagree stop a run. It replaced 0.10's contract, which
nothing depended on yet, and is the release candidate for 1.0 in its place.

## 1.0: bug fixes

From 0.11 to 1.0, mason takes only bug fixes and real gaps: something it says it does and
doesn't, or something a pack needs and can't do. Nothing else is added. 1.0 is released once
mason and a suite of packs have been in use on real projects for a few weeks, with what that use
turns up fixed, and after a security review of mason and its packs together.

Gaps found so far:

- **A pack's skills are installed with it.** `mason pack install` installs only the pack's code,
  and its skills need `mason skills install` from the same tag, so reinstalling a pack leaves
  its skills at the old release and `mason doctor` failing on them. `mason pack install` and
  `mason pack sync` should install the pack's skills from the same source and tag: for a git
  repository, its directory at that tag; for a local directory, that directory. A pack from a
  package index has no skills to fetch there, and mason should say so.
- **A skill a pack drops is removed.** When a pack is installed again or synced, its skills that
  the new release no longer ships are removed, so a renamed or retired workflow doesn't linger
  and fail `mason doctor`. Every workflow's skill is now a pack's, so this covers them all;
  mason's own skill, `skill-changes`, is installed with mason.
- **`mason doctor` names the command that fixes a skill.** A skill that needs another mason gets
  a generic hint (`mason skills install <source>@<tag>`). mason knows which pack ships the skill
  and where the pack came from, so the hint should be the exact command.

## After 1.0

A new feature comes from experience in use, a problem met rather than an idea, and is designed
here before it is built. The ideas and open questions recorded before 1.0 were unproven, so they
were dropped from this page; they are in its history (commit 8d630db) for when experience calls
for one. Workflows to add are the packs' to plan, not mason's.

Proposed from use so far:

- **One report from several workflows** (from the dependabot pack, whose report and
  retrospective publish separately). A target `append:<workflow>` publishes a result into the
  latest published copies of another workflow's result, as a section after it, in the order the
  workflows ran:

  ```toml
  [dependency-retrospective]
  publish = ['append:dependency-report']
  ```

  - **A section, not text added to the end.** Each workflow's part sits between hidden markers
    with its own reference (`<!-- mason:section dependency-retrospective/2026-12 … -->`), so
    publishing either result again replaces only its own part: a daily run doesn't add the same
    section again, and the report published again keeps the sections after it. The report's
    reference stays first, so what reads a post (`posts.py`) still finds the report.
  - **Where the named workflow's latest result was published**, as its `published.json` says:
    an issue's body is updated, a `file:` or `pdf:` copy rewritten with the sections. A
    discussion can't be rewritten (§8.2 of `workflows.md`), so there the section is a comment.
    `review` and `pull-request` take no sections.
  - **Nothing to append to yet** (the report hasn't been published) is a failed publish, kept in
    `failed.json` and the inbox, and retried by `mason publish`, as any other.
  - **Checked when the settings are read:** the named workflow is enabled for the project and
    isn't the workflow itself, and a body with its sections is held to its target's limit
    (65,536 characters on GitHub).
