---
status: complete
updated: 2026-12-17
---

# Roadmap

mason is complete. What it does is described in `design.md`, `workflows.md` and `packaging.md`,
and what packs can depend on in `packs.md` §9; what was released is in `CHANGELOG.md`, and the
work in progress is recorded in mason's journal. What is left is to release it, use it, and fix
what that use turns up. No new features are planned until then.

## 0.10: the release candidate

Released 2026-12-17, with mason-packs moved to its contract (`packs.md` §9).

## 1.0: bug fixes

From 0.10 to 1.0, mason takes only bug fixes and real gaps: something it says it does and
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
