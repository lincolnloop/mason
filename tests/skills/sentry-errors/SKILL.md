---
name: sentry-errors
description: 'A stand-in for the sentry-errors workflow skill, for mason''s tests.'
version: 2.0.0
metadata:
  mason-requires: '>=0.9,<0.10'
  mason-task: 'Run the Sentry errors workflow for this project'
  mason-schedule: 'weekly mon 07:00'
  mason-kind: 'check'
  mason-produces: 'finding/2'
  mason-category: 'errors'
  mason-env: 'SENTRY_AUTH_TOKEN'
---

A stand-in for the sentry-errors workflow skill, now in mason-packs: its metadata, for mason's tests.
