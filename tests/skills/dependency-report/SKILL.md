---
name: dependency-report
description: 'A stand-in for the dependency-report workflow skill, for mason''s tests.'
version: 1.11.0
metadata:
  mason-requires: '>=0.9,<0.10'
  mason-task: 'Run the dependency report for this project'
  mason-schedule: 'monthly day 2 06:00'
  mason-kind: 'report'
  mason-produces: 'dependency-report/1'
  mason-category: 'dependencies'
  mason-reads: 'dependency-assessment'
  mason-github: 'alerts, discussions'
---

A stand-in for the dependency-report workflow skill, now in mason-packs: its metadata, for mason's tests.
