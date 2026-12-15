---
name: dependency-upgrades
description: 'A stand-in for the dependency-upgrades workflow skill, for mason''s tests.'
version: 3.8.0
metadata:
  mason-requires: '>=0.9,<0.10'
  mason-task: 'Run the dependency upgrades for this project'
  mason-schedule: 'daily 07:00'
  mason-kind: 'check'
  mason-produces: 'change/2, finding/2'
  mason-category: 'dependencies'
  mason-acts-on: 'dependency-assessment: example.upgrade'
  mason-approval: 'none'
  mason-tools: 'Bash(make *), Bash(npm *), Bash(pip-compile *)'
  mason-github: 'alerts'
---

A stand-in for the dependency-upgrades workflow skill, now in mason-packs: its metadata, for mason's tests.
