---
name: sentry-fixes
description: 'A stand-in for the sentry-fixes workflow skill, for mason''s tests.'
version: 1.0.0
metadata:
  mason-requires: '>=0.9,<0.10'
  mason-task: 'Run the Sentry fixes for this project'
  mason-schedule: 'daily 08:00'
  mason-kind: 'check'
  mason-produces: 'change/2, finding/2'
  mason-category: 'errors'
  mason-acts-on: 'sentry-errors: code_fix'
  mason-approval: 'each'
  mason-tools: 'Bash(make *), Bash(npm *)'
---

A stand-in for the sentry-fixes workflow skill, now in mason-packs: its metadata, for mason's tests.
