---
name: sentry-retrospective
description: 'A stand-in for the sentry-retrospective workflow skill, for mason''s tests.'
version: 1.8.3
metadata:
  mason-requires: '>=0.9,<0.10'
  mason-task: 'Run the Sentry retrospective for this project'
  mason-schedule: 'monthly day 3 06:00'
  mason-kind: 'report'
  mason-produces: 'sentry-outcomes/2, finding/2'
  mason-category: 'errors'
  mason-env: 'SENTRY_AUTH_TOKEN'
---

A stand-in for the sentry-retrospective workflow skill, now in mason-packs: its metadata, for mason's tests.
