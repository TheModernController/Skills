# Verified versions (environment 2026-11-28; kit files 2026-12-19)

| Component | Version | How it was verified |
|---|---|---|
| Windows | 11 Pro, build 26200 | The development machine |
| WSL | 3.0.5 (kernel 6.18.58.1) | `wsl --version` |
| Linux | Ubuntu 24.04 LTS (WSL image `Ubuntu-24.04`) | `wsl --install Ubuntu-24.04` |
| Docker Engine | 29.10.1, Compose v5.8.1; a fresh install on 2026-12-19 got 29.10.2 | Docker's official apt repository (it installs the newest release) |
| Hermes Agent | v0.23.5 | Image `nousresearch/hermes-agent@sha256:bc79a80fc9cb97521f4380c5d5b2ad88e2469e50fc1d5027339bbb42cc206854` (amd64 `sha256:e02c561e146cb9189ffaea3d6e9ff545abec6659400e96d6edf9e4d3897f26e9`). Its `install-stamp.json` and `image-provenance.json` name commit `a428f5344f777ccafe389c79d5b09384abef1437`, the commit of the official [v0.23.5 release tag](https://github.com/NousResearch/hermes-agent/releases/tag/v0.23.5) (created by Hermes Release Automation; unsigned). The image is published by that repository's `.github/workflows/docker.yml` |
| Python, in the image | 3.14.9 | `python --version` |
| Model | `claude-sonnet-5-5` through the Anthropic API | Pricing checked 2026-11-28 |

## Kit files (Part 1 release)

| File | Version | Verified |
|---|---|---|
| `scripts/forecast.py` | 0.5.0 | The answer key, 31/31 including LibreOffice's recalculation of the workbook; overpayment treatments 27/27; business options (early payment, customer discount, supplier terms, credit-line draw) 12/12; 2026-12-19 |
| `scripts/refresh.py` | 0.1.0 | Weekly drops: validation, roll-forward, comparison, last good forecast kept on failure, re-runs; 45/45 on the example drops, 2026-12-19 |
| `scripts/keeper.py`, `memory.py`, `register.py`, `dashboard.py`, `request.py` | 2026-12-19 | 70/70 checks: memory and approval rules, the task list's rules, publishing to the local stand-in sheet (failed, interrupted and mismatched publishes), schedule catch-up, example replay |
| `skills/cash-flow-analyst/SKILL.md` | 0.4.0 | Model runs through Hermes with Claude Sonnet 5.5 on the example's two weeks: briefings, memory through a restart, a business question, a proposal, a refused drop; 2026-12-19 |
| `setup/team.sh`, `setup/first-run-check.sh` | 2026-12-19 | Run on the development machine: the first-run check passes 11/0 with the keeper and the new isolation checks |
| The Google Sheets connection | layout version 4 | Tested on a real private Google Sheet through a service account (2026-12-19): layout, two weekly drops, a re-run after an approval, a refused drop, and the read-back check after every publish. Also tested against the kit's local stand-in |

## Python packages

- **Workers' image** (`/opt/fas-venv`): installed with `--require-hashes` from `docker/requirements-bot.txt` (linux/amd64 wheels): openpyxl 3.1.5, et_xmlfile 2.0.0, matplotlib 3.11.2, numpy 2.5.5, pillow 13.0.0, contourpy 1.4.0, cycler 0.12.1, fonttools 4.69.1, kiwisolver 1.5.1, packaging 26.4, pyparsing 3.3.3, python-dateutil 4.0.0, tzdata 2026.6.
- **Keeper's image** (the workers' image plus `docker/requirements-keeper.txt`, hashed, resolved 2026-12-01): google-auth 2.63.1, requests 2.34.2, cryptography 51.0.0, cffi 2.1.1, pycparser 3.12, pyasn1 0.6.5, pyasn1_modules 0.4.2, certifi 2026.11.20, charset_normalizer 3.5.3, idna 3.20, urllib3 2.8.0.

## Development-only check (not needed to use the kit)

The workbook formulas were recalculated in LibreOffice 25.2.3.2, on Debian trixie-slim (`debian@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0`), and the results matched the answer key.
