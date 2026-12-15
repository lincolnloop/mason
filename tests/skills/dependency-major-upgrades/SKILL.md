---
name: dependency-major-upgrades
description: 'A stand-in for the dependency-major-upgrades workflow skill, for mason''s tests.'
version: 1.0.0
metadata:
  mason-requires: '>=0.9,<0.10'
  mason-task: 'Run the major dependency upgrades for this project'
  mason-schedule: 'daily 07:30'
  mason-kind: 'check'
  mason-produces: 'change/2, finding/2'
  mason-category: 'dependencies'
  mason-acts-on: 'dependency-assessment: example.major_upgrade'
  mason-approval: 'each'
  mason-tools: 'Bash(make *), Bash(npm *), Bash(pip-compile *)'
  mason-github: 'alerts'
---

A stand-in for the dependency-major-upgrades workflow skill, now in mason-packs: its metadata, for mason's tests.
