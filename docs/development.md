# Development and agent guide

## Naming and compatibility

The distribution is `leetcli-cn` and its command is `lc`. The internal Python package remains `zed_leetcode`, the managed workspace remains under `~/.local/share/zed-leetcode/`, and the macOS Keychain service remains `zed-leetcode/leetcode.cn` for backward compatibility. Do not rename or migrate these storage identifiers without a tested, non-destructive migration. The project has not been published to PyPI; `leetcli` is an unrelated existing package.

## Architecture

- `cli.py`: command parsing and orchestration. The global `--workspace` precedes the subcommand.
- `study_plan.py`: validates bundled and cached catalogs and writes catalogs and progress atomically, separately from problem metadata and attempt files.
- `workspace.py`: managed workspace path, initialization, activation, metadata, non-destructive file generation, and attempt selection. Default is `~/.local/share/zed-leetcode/workspace`; it is independent of the caller's cwd. Explicit workspaces must be initialized before use.
- `client.py`: undocumented website API boundary, including bounded public image downloads. China search/fetch/submission may break; see `api-research.md`.
- `statement.py`: HTML-to-Markdown rendering, separate from plain-text test case extraction. The workspace writes the generated statement and assets without touching other files on refresh.
- `auth.py`: optional isolated Chrome login and macOS Keychain. `LEETCODE_SESSION` and `LEETCODE_CSRF_TOKEN` override Keychain only when both are set.
- `runner.py` and `worker.py`: one isolated subprocess per case with a deadline. Isolation is not a security sandbox.
- `tests/`: offline unit and CLI integration tests. `examples/` is hand-authored, not scraped.

## Test

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 -m venv /tmp/lc-dev-venv
/tmp/lc-dev-venv/bin/pip install .
/tmp/lc-dev-venv/bin/lc --help
```

Tests use mocks and temporary directories; they must not access real accounts or create files in the developer's managed workspace. A real submission changes the account and requires explicit permission. Do not assume a mock verifies the current website protocol. To manually inspect workspace behavior safely, set `HOME` to a disposable temporary directory and run `lc status`, `lc fetch --import-file ...`, and `lc test` from a separate disposable directory. Never print credentials or authenticated response bodies.

## Refresh the installed CLI

After merging a CLI change, use a clean `main` checkout and fast-forward it to the remote before reinstalling. For the local uv tool installation:

```sh
git pull --ff-only
uv tool install --force --reinstall-package leetcli-cn '.[login]'
lc help
```

Use `--reinstall-package leetcli-cn` to refresh the cached build when source changes without a version bump; `--force` alone can reinstall a stale wheel. Keep the login extra; reinstalling only replaces the tool, not the managed workspace or Keychain entries. Verify the installed command with a disposable `HOME` and workspace, without opening Zed, logging in, or submitting. If the checkout or installation is blocked, report that the local tool was not refreshed; do not replace it with the contents of a dirty or unmerged checkout.

## Workspace compatibility

There is no automatic migration: older cwd-based workspaces can be selected using `lc --workspace /absolute/path status`, including when invoked outside that directory. Initializing an existing workspace does not reset its config. `--force` can overwrite the problem-level files, including the original `solution.py`, but does not touch later attempts. The original solution is implicitly attempt #1. Retries reserve numbered directories under `attempts/` and start from `metadata.json`’s optional `starter` (or a generated blank method for older problems); they do not copy previous attempts. The newest numbered directory selects the attempt. The editor, runner, and submission use that same attempt without changing shared test data. Changing these guarantees requires regression tests and clear migration documentation.

## Study plan catalog

The packaged `src/zed_leetcode/plans/hot100.json` contains only study-plan metadata and preserves the public China-site group and problem order. On an intentional catalog update, verify the official snapshot and check the count, unique IDs and slugs, and ordering. An explicit `lc plan fetch` caches normalized metadata in `.leetcode/plan-catalogs/`, overriding the bundled catalog of the same name. The remote `top-100-liked` slug maps to the existing `hot100` key. Progress remains keyed by plan and problem slug, and replacing a catalog does not rewrite progress. Package builds must include the bundled JSON catalog.

## Zed

`lc open` calls `zed --existing --wait` with only the problem and solution files, never the managed root. Zed’s wait mode changes file-only workspace matching; the subprocess stays in the background so `lc open` does not wait for the tabs to close. Test the CLI invocation with a fake or mocked subprocess. Task/keymap snippets are documented in `zed-integration.md`; never change the user's global configuration automatically. Installing or launching Zed is optional for core CLI tests.
