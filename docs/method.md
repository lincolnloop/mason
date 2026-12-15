---
status: draft
updated: 2026-11-11
---

# Method

A workflow's value is in its checks: the ones that stop a wrong conclusion before it becomes a
PR. Most of them were learned from a mistake that looked reasonable at the time. This page lists
them with the reason for each, so a skill that implements them can be changed on purpose. A
skill's `SKILL.md` is the operational form; this page is the why.

Each pack gives the reasons for its own workflows' checks in its `method.md`, beside its skills
(mason-packs). This page keeps what holds across every workflow.

## Across all workflows

- **Autonomy levels:** unattended, confirm first, or person only (`design.md` §6). A PR's review
  is its confirmation.
- **Mark every claim** *verified* (checked against code or data) or *inferred*.
- **Keep timeless rules apart from facts with a lifecycle.** Timeless rules go in skills. Facts
  with a lifecycle go in project memory, with a status and a date; graduate them or delete them.
