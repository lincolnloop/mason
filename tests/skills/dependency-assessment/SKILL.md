---
name: dependency-assessment
description: 'A stand-in for the dependency-assessment workflow skill, for mason''s tests.'
version: 1.8.0
metadata:
  mason-requires: '>=0.9,<0.10'
  mason-task: 'Run the dependency assessment for this project'
  mason-schedule: 'daily 06:00'
  mason-kind: 'check'
  mason-produces: 'assessment/1, finding/2'
  mason-category: 'dependencies'
  mason-github: 'alerts'
---

A stand-in for the dependency-assessment workflow skill, now in mason-packs: its metadata, for mason's tests.
