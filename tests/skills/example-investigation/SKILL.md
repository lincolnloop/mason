---
name: example-investigation
description: 'A workflow of the test pack (tests/pack): it investigates what the brief asks, read-only, for mason''s tests.'
version: 1.0.0
metadata:
  mason-requires: '>=0.9,<0.10'
  mason-task: 'Run the example investigation for this project on {brief}'
  mason-inputs: 'brief'
---

Investigates what the brief asks, and keeps what it found with `mason save-result`.
