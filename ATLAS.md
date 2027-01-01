# Atlas: system map

Level 1 of the code atlas. Open the folder map of the area you change, then the file descriptions in it.

## Code

- [`src/headless_pr_workflow/`](src/headless_pr_workflow/ATLAS.md) — the Python package: PR context, approval and merge checks, catalog, atlas check.
- [`src/headless_pr_workflow/dispatcher/`](src/headless_pr_workflow/dispatcher/ATLAS.md) — dispatcher building blocks: facts, scheduler, status.
- [`src/headless_pr_workflow/cli/`](src/headless_pr_workflow/cli/ATLAS.md) — the `hpw` command line entry points.
- [`src/headless_pr_workflow/github/`](src/headless_pr_workflow/github/ATLAS.md) — GitHub reads: PR context and review threads.
- [`scripts/`](scripts/ATLAS.md) — shell and Python scripts the workflow commands and the dispatcher run.
- [`scripts/lib/`](scripts/lib/ATLAS.md) — libraries the dispatcher scripts source, and the App token helper.
- [`scripts/lib/app-token-bin/`](scripts/lib/app-token-bin/ATLAS.md) — the `gh` wrapper that supplies a fresh App token.
- [`tests/`](tests/ATLAS.md) — the pytest suite, shell tests and shared test helpers.

## Documentation and workflow

- [`docs/`](docs/ATLAS.md) — workflow policy, decisions, lessons and detailed maps.
- [`.github/workflows/`](.github/workflows) — CI (`pytest` check), dispatcher, board status and review bookkeeping.
- [`.claude/commands/`](.claude/commands) — the slash commands: refine, implement, review, merge, cleanup, verify-closure.
- [`specs/`](specs) — one folder per Epic with its spec.
- [`examples/`](examples) — adapter and GitHub Actions examples for other repositories.
- [`.hpw/`](.hpw) — repository configuration read by HPW tools, such as the atlas config.

## Root files

- [`AGENTS.md`](AGENTS.md) — project guidance for assistant sessions.
- [`pyproject.toml`](pyproject.toml) — package metadata, dependencies and the `hpw` entry point.
- [`conftest.py`](conftest.py) — pytest setup shared by every test, including the temp root.
