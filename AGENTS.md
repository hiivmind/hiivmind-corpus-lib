# AGENTS.md — hiivmind-corpus-lib

The corpus capabilities: one `Corpus` object over a corpus directory, used by the corpus instance of agent-core (`hiivmind-corpus-agent`). It runs no command and imports neither agent-core nor the instance, only `agent_tools.records` (`tests/test_layering.py`). Its planning lives with agent-core's, in `hiivmind-central` (`04.planning/hiivmind-agent-core/`), a private repository that maintainers check out beside this one; read `../hiivmind-central/AGENTS.md` before you change anything there.

## Tooling

Hatch owns every environment; `hatch.toml` declares them and [TESTING.md](TESTING.md) describes them. Do not make a virtual environment, `pip install`, or run `uv sync`, `uv pip` or `uv run` against them.

- `hatch run test_github:test [args]`: the base install; the tests that need an extra skip.
- `hatch run test_extras:test [args]`: every extra; the whole suite.
- `hatch run ruff:check`, `hatch run mypy:check`, `hatch run radon:radon-cc`.
- `agent-tools` comes from `../hiivmind-agent-core/packages/agent-tools`, a checkout beside this one, as CI checks it out.
- A dependency changes in `pyproject.toml` or `hatch.toml`; hatch syncs the environment on the next `hatch run`. No lock file is kept: `uv.lock` is ignored. To start an environment again: `hatch env remove <env>`, then `hatch env create <env>`.
- Run only the test files a change touches; both suites once, before a pull request. CI runs them on every pull request.
