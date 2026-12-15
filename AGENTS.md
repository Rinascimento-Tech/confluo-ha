# Confluo Home Assistant — Agent Guide

## Repository layout
- `custom_components/` — HACS integration for Home Assistant.
- `confluo_*` — Home Assistant add-ons (Synapse, Mautrix bridges, `confluo_custom_bridge`, `confluo_ai_bot`).
- `tests/` — Integration unit tests.

## Verification commands
Run the unified local verification suite via `mise`:
```bash
mise run check
```
This runs `ruff check .`, `ruff format --check .`, and `pytest -q` via `uv run --isolated` using `requirements_test.txt`.

GitHub Actions (`.github/workflows/ci.yml`) additionally validates `hassfest`, HACS metadata, and all add-on manifests (`action-addon-linter`).

## Conventions
- **Public repository**: Keep all issues, PRs, commit messages, and comments in English. Do not include local paths, hostnames, secrets, or personal data.
- **Security**: Never disclose exploitable vulnerabilities in public issues or PRs; use private GitHub Security Advisories.
- **Coordination**: Track overarching roadmap work in `Rinascimento-Tech/confluo` issues and link cross-repo PRs back to them.
