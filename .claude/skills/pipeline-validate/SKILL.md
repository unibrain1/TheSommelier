---
name: pipeline-validate
description: Validate existing JSON outputs without re-running the pipeline
disable-model-invocation: true
---

# Pipeline Validate

Quick validation of existing generated JSON files. Does NOT fetch or regenerate — just checks what's already on disk.

## Workflow

1. **Validate the outputs**:

   ```bash
   python3 .claude/skills/pipeline-validate/validate.py
   ```

2. **Report**: PASS or FAIL with details. If a file is more than 24 hours old, say that it can be stale.
