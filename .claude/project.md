# Project facts for devkit commands

The flow commands read this file. Claude Code does not load it in a normal
session. Each fact is one line: a dash, the key, a colon, and the value in
backticks. The keys are in
<https://github.com/unibrain1/devkit/blob/main/docs/project-md.md>.

- test: `.venv/bin/python -m pytest tests/ -v --tb=short`
- test_quick: `.venv/bin/python -m pytest tests/ -q --ignore=tests/test_pipeline_e2e.py`
- lint: `pre-commit run --all-files`
- verify: `SKIP=test-quick pre-commit run --all-files && .venv/bin/python -m pytest tests/ -q --tb=short`
- plans: `docs/plans`
- release_notes: `docs/releases/{version}.md`
- private_paths: `.env scripts/plan_config.py config/plan.yaml config/holidays.yaml config/evolution_tracks.yaml docker-compose.override.yml docs/plans`
- deploy: `Local deploy skill (.claude/skills/deploy, not in git)`
- milestone_checks: `scripts/check-release-notes.sh`
- release_checks: `scripts/check-release-notes.sh`
- deploy_on: `image`
- family: `container-ghcr`
