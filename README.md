# LeetCLI CN

A small Python 3.11+ CLI for local algorithm practice in Zed or any editor. No runtime dependencies. China-site search, fetch and submission use undocumented website endpoints, which may change or reject access. Login and submission have been verified with one real China-site account and a Two Sum submission; behavior is not guaranteed. Use only where permitted. See [API research](docs/api-research.md).

## Install

```sh
cd /path/to/leetcli-cn-source
uv tool install '.[login]'  # includes isolated-browser login and macOS Keychain support
# alternatively: python3 -m venv .venv && .venv/bin/pip install .
lc --help
```

This project has not been published to PyPI. Install from this checkout; do not install the unrelated `leetcli` package from PyPI. If upgrading from the old `zed-leetcode` uv tool, first run `uv tool uninstall zed-leetcode` to avoid an `lc` executable conflict, then install this checkout. Uninstalling the old tool does not delete its Keychain credentials or workspace files. For the venv alternative, use its absolute `bin/lc` path or activate it. To run tests on the project itself: `PYTHONPATH=src python3 -m unittest discover -s tests -v`.

Run `lc help` to list commands or `lc help test` for command-specific options. `lc --help` and `lc test --help` also work. Help does not create a workspace.

## Start practicing

From **any directory**, including an unrelated Git repository:

```sh
lc search "两数之和"
lc fetch two-sum        # or lc fetch --import-file /path/to/example.json
lc open                 # open the active problem files in an existing Zed workspace
lc test
lc submit
lc list
lc use 1
lc status               # show workspace path and active problem
```

The first workspace command automatically creates `~/.local/share/zed-leetcode/workspace/`, using the China site. The legacy directory name is intentionally retained to preserve existing data after the rename. Nothing is created in the current directory. Your solutions are ordinary files in that workspace; back them up if needed. `lc init` is optional and idempotent for an existing workspace; `lc init --site global` selects the international site only when creating a new one (online search and submission currently support China only).

To deliberately use an existing or separate workspace, put the global option **before** the command: `lc --workspace /path/to/workspace status`. To create a custom workspace, use `lc --workspace /path/to/workspace init` first. This explicit opt-in may write there; never point it at an unrelated repository accidentally. Old workspaces are not automatically discovered, moved or deleted: select them with `--workspace` to retain access. Do not move existing solution files without backing them up.

Problems are saved under `problems/0001-two-sum/{problem.md,solution.py,test_cases.json,metadata.json}`. Fetching an existing problem never overwrites those files unless `--force` is passed; `--force` replaces all four, including the original solution (attempt #1), but does not replace later attempts. Back up your work first.

Create an import JSON following `examples/two-sum.json`: required fields are numeric `id`, hyphenated alphanumeric `slug`, `title`, `difficulty`, `method`, and `params` (argument names in order). Optionally supply `description`, `template` (complete Python3 solution stub), and `cases`. If no template is supplied, a `Solution` method stub is generated. Without cases, a TODO is created, not an invented answer. You may manually transfer information you are entitled to use from the website. For online fetch, the website's Python3 snippet is used when available. Simple single-line JSON examples are extracted conservatively; review the resulting test cases. Unsupported examples are left for manual completion.

## Study plans

```sh
lc plan start hot100
lc plan next            # select the first unmarked problem; fetch only if missing
lc open
lc plan done            # mark the active problem after working through it
lc plan status          # progress, next problem, and review list
```

The [China-site Hot 100](https://leetcode.cn/studyplan/top-100-liked/) is available offline by default. To download another public China-site study plan or refresh Hot 100:

```sh
lc plan fetch 'https://leetcode.cn/studyplan/leetcode-75/'
lc plan start leetcode-75
lc plan fetch hot100       # refresh the Hot 100 catalog under the same name
```

Use `lc plan list` to find bundled and downloaded plans, or `lc plan show hot100` to see the grouped catalog. Fetch takes a slug or a `leetcode.cn/studyplan/` link; it downloads only catalog metadata, with no login or account sync. It does not change the active plan, practice marks, or your solutions. Start the new plan explicitly. Browsing and recording progress work offline; `lc plan next` fetches only the selected missing problem. Progress is stored in `.leetcode/plans.json` and online catalogs in `.leetcode/plan-catalogs/` within the local workspace. A failed refresh leaves the prior catalog intact. Search by title, personal problem lists, and restricted plans are not supported.

If you used hints or read a solution, run `lc plan done --review`. This advances the normal sequence but keeps the problem on the review list. To revisit it, run `lc plan next --review`, then `lc retry` and `lc open`. When you are satisfied, `lc plan done` clears the review mark. If a problem is not supported by local fetch or the local runner (such as some design or tree/list problems), you can practice it on the website and record it with `lc plan done <id-or-slug>`. A local PASS or online Accepted does not mark anything automatically.

## Retry a problem

```sh
lc retry two-sum   # create and select a fresh attempt for an existing problem
lc open            # open the statement and this attempt in Zed
lc test            # run the shared test cases against this attempt
lc attempts        # list solution paths; * marks the current attempt
```

Omit the problem identifier to retry the active problem. The original `solution.py` remains attempt #1; later attempts are stored in `attempts/0002/solution.py`, `attempts/0003/solution.py`, and so on. `lc retry` works offline. It uses the saved starter from a new fetch/import, or generates a blank method from existing metadata for older problems. It does not use code from a prior attempt or change the problem statement and tests.

`lc open`, `lc test`, and `lc submit` use the newest attempt for the selected problem. `lc status` shows its number and path. If the newest attempt folder exists but its solution is missing, those commands report an error instead of silently using an older answer. Use `lc attempts` to find and open an earlier file manually.

## Illustrated statements

Online fetch saves the problem as Markdown, with supported images in a local `assets/` folder next to `problem.md`. Use a Markdown preview to see the diagrams offline. In Zed, focus `problem.md`, then press **Cmd+K, V** to open the preview to the side (or use `markdown: open preview to the side`).

For a previously fetched China-site problem, use `lc refresh add-two-numbers` (or `lc refresh` for the active problem). This replaces **only** `problem.md` and adds any new images; it does not change your solution, test cases, metadata, or active selection. Back up any notes you wrote directly in `problem.md` before refreshing. It does not require login. Unsupported or unavailable images are marked in the statement with a link to the original problem below. The preview is not a full copy of the web page.

## Local test and submit

Edit the current attempt’s `solution.py` and the problem’s shared `test_cases.json`. Cases are ordered positional JSON arguments and an expected JSON value, e.g.:

```json
{"version": 1, "cases": [{"args": [[2, 7], 9], "expected": [0, 1]}]}
```

`null` is a valid expected result; **omitting** `expected` marks a case incomplete. Incomplete cases, errors, wrong answers and timeouts fail the command. `lc test [id-or-slug] --timeout 3` runs each case in a separate Python subprocess. Normal JSON primitives, nested arrays and objects are supported. For Two Sum (#1, `two-sum`), the expected pair of distinct integer indices may be returned in either order. Existing workspaces use this rule without refetching. Other comparisons are exact (except numbers compare by Python numeric equality); other unordered answers, floating tolerances, in-place mutation, TreeNode/ListNode and interactive or design problems need manual adaptations. Standard `typing` names are available to common LeetCode templates.

The runner executes your code with your user privileges: **it is not a sandbox**. Only run trusted code. Timeout limits each case, not system resources; solution stdout/stderr are suppressed. Exceptions are displayed. Test input/output is written to a temporary directory and removed after the run.

Run `lc login` once to open a fresh isolated Google Chrome session, log in on the China site, and store the verified session in macOS Keychain. This uses Playwright and Keyring (install the `login` extra), requires Google Chrome on macOS, and does not read your existing browser profile or cookies. The browser uses a temporary profile; an abnormal termination may leave temporary browser files behind. `lc logout` removes the Keychain entry (it does not revoke the server session). Login and submission have been verified once with a real account. `lc submit [id-or-slug]` submits Python3 code to the China site and polls up to 60 seconds. Alternatively set both `LEETCODE_SESSION` and `LEETCODE_CSRF_TOKEN` in the process environment; these override Keychain. Do not put secrets in files, shell history, Zed task configuration, or Git. The endpoint is undocumented and may change. If the result is unknown or polling times out, check the existing submission before retrying to avoid duplicates. Numeric fetch searches the first 50 results and may fail to resolve an ID; use its slug instead. Search returns at most 50 results. Global-site search and submission are not implemented.

## Zed

Run `lc open` from the integrated terminal of your active local Zed project. It asks Zed to open only the problem and solution tabs; it does not open the managed directory as a project or write files into your current project. See [docs/zed-integration.md](docs/zed-integration.md) for version requirements, window behavior, and optional task and keymap entries.
