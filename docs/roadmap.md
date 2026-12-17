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

Released when there are no loose ends: the packs in mason-packs pass against it, having moved to
the 0.10 contract (`packs.md` §9: their own credentials, the key/value store, tests through the
API), and nothing in mason is half-done.

## 1.0: bug fixes

From 0.10 to 1.0, mason takes only bug fixes and real gaps: something it says it does and
doesn't, or something a pack needs and can't do. Nothing else is added. 1.0 is released once
mason and a suite of packs have been in use on real projects for a few weeks, with what that use
turns up fixed, and after a security review of mason and its packs together.

## After 1.0

A new feature comes from experience in use, a problem met rather than an idea, and is designed
here before it is built. The ideas and open questions recorded before 1.0 were unproven, so they
were dropped from this page; they are in its history (commit 8d630db) for when experience calls
for one. Workflows to add are the packs' to plan, not mason's.
