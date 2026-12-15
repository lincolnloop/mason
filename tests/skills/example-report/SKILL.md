---
name: example-report
description: 'A workflow of the test pack (tests/pack): it counts things and keeps the count as tally/1, for mason''s tests.'
version: 1.0.0
metadata:
  mason-requires: '>=0.9,<0.10'
  mason-task: 'Run the example report for this project'
  mason-schedule: 'monthly day 1'
  mason-kind: 'report'
  mason-produces: 'tally/1'
---

Counts things, and keeps the count with `mason save-result`.
