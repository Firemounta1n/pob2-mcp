# Contributing to pob2-mcp

Start with the [architecture](docs/architecture.md) and [tool reference](docs/tools.md). Keep a change focused on one workflow and its tests. For a bug report, include the MCP and PoB versions, access flags, expected result and a minimal synthetic example. Remove personal paths, real builds, character names, cache files, credentials, tokens and trade receipts.

## Run the tests

Use PowerShell on 64-bit Windows with [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer. From the repository root, run the following. The development group provides Ruff and the JSON Schema validator.

```powershell
uv sync --python 3.13
uv run ruff check src tests tools
uv run ruff format --check src tests tools
uv run python -m unittest discover -s tests -v
uv run python tools/check_package.py
```

With no fixture variables set, the regular suite skips tests that need a native PoB installation or a separately installed wheel. It exercises synthetic data, access modes, documentation and MCP examples. No game, account or real trade request is needed.

## Check the package

`tools/check_package.py` runs `uv build` in a temporary output directory, checks the source archive and wheel against the checkout and installs the wheel into a separate environment. It starts the installed server over stdio with a temporary XML folder, checks the tool catalog and reads every guide topic. Without `POB2_TEST_HOME` it uses empty placeholder files for discovery and never executes them. These checks do not install a tool globally.

When adding a runtime asset, update [package data](pyproject.toml) and the distribution check. For source-only files such as docs and native fixtures, check [MANIFEST.in](MANIFEST.in). The [skill](skills/pob2-gear/SKILL.md) and its references are the source of the guide shipped in the wheel.

## Native tests

Use a **separate, unmodified** installation of a supported PoB2 release. The native suite executes its Lua engine on synthetic builds. Bridge installation, rollback, edits, saves and trade simulations use disposable test data. Network responses in trade tests are synthetic.

```powershell
$env:POB2_TEST_HOME = "C:\Tests\PoB2-Stock"
uv run python -m unittest discover -s tests -v
uv run python tools/check_package.py
```

To test a specific wheel already installed in a separate Windows virtual environment, point `POB2_WHEEL_PYTHON` to that environment's Python. The test rejects an editable install. Set both variables for the full native and installed-wheel suite in one run.

```powershell
$env:POB2_WHEEL_PYTHON = "C:\Tests\pob2-wheel\Scripts\python.exe"
uv run python -m unittest discover -s tests -v
```

Clear the variables after testing, or close the test shell.

```powershell
Remove-Item Env:POB2_WHEEL_PYTHON, Env:POB2_TEST_HOME -ErrorAction SilentlyContinue
```

## Submit a change

- Keep saved XML, character cache and editor revisions distinct. Check read-only defaults, optional flags and rejected inputs. Preserve the separation between planning a search and submitting it.
- For a tool change, update [the reference](docs/tools.md), [argument examples](src/pob2_mcp/guide_tools.py), the affected [guide chapters](skills/pob2-gear/SKILL.md) and relevant tests. Verify the default and optional catalogs.
- In `docs/`, put `<!-- example pob_compare -->` immediately above a JSON block of arguments, using the actual tool name. The tests validate it against the registered schema without executing it. Use `<!-- fragment -->` for partial inputs.
- For a bridge change, check both stock line endings, previous installs, backup handling and rollback. State whether users need to reinstall the bridge or restart PoB.
- For user-visible changes, add a short entry under [Unreleased](CHANGELOG.md). Describe the effect on users. Link [migration steps](docs/upgrading.md) for breaking changes.
- In the PR, give reproduction steps, the tests run and any checks still outstanding. Keep logs free of local data.

## Prepare a release

1. Review the changes since the preceding public tag. Choose a new version for the package in `pyproject.toml`. Check the version reported by the freshly installed server.
2. Move the relevant changelog entries under the release version and actual publication date (`YYYY-MM-DD`). Keep an `Unreleased` section for subsequent changes. Link the published release and comparison in the repository that hosts the tags. Group internal iterations under the build that shipped them.
3. Build from a clean checkout with `uv build`. Check the source archive, wheel and packaged guide. Run the native and installed-wheel checks above. Record any skipped coverage.
4. Verify the SHA-256 digests of the exact artifacts intended for distribution. If distributing a separate skill, include the whole `pob2-gear` directory. Keep installation notes, bridge compatibility and links consistent with the changelog.
