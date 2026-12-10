# Zed integration

Run `lc open` from the integrated terminal of the local Zed project where you want the tabs. It passes only `problem.md` and the current attempt’s `solution.py` to [the Zed CLI](https://zed.dev/docs/reference/cli) with `--existing --wait`. On Zed 1.30.2, wait mode prefers the active local workspace for file-only requests instead of switching to another project that contains the files. `lc` starts Zed’s waiting command in the background so the terminal remains usable. The files stay in the managed workspace by default; nothing is copied into your current repository, and no Zed settings are changed. Use a `zed` CLI that supports both flags. Zed still controls the choice of window; if no local project is open, it may open a window. Remote Zed projects are not supported for this workflow.

When starting over, run `lc retry`, then `lc open` to load the newly created solution. Older solution tabs that are already open are not closed automatically; `lc status` shows the current file. The test and submit tasks use that file, not the currently focused tab.

To see diagrams, focus `problem.md` and run `markdown: open preview to the side` from the command palette (default macOS keys: **Cmd+K, V**). Images are stored with the problem and do not need to be added to the current project. For an older China-site problem, `lc refresh <id-or-slug>` updates only the statement and its images, not your solution or tests. Back up notes you wrote in `problem.md` first.

For optional [Zed Tasks](https://zed.dev/docs/tasks) and [key bindings](https://zed.dev/docs/key-bindings), save edits before testing: `save: all` below does this automatically.

Add these entries to your **global** Zed `tasks.json` array using `zed: open tasks` (merge rather than overwrite). This makes the tasks available in any workspace without modifying its Git files:

```json
[
  {"label": "LeetCode: Test", "command": "lc", "args": ["test"], "save": "all", "reveal": "always"},
  {"label": "LeetCode: Submit", "command": "lc", "args": ["submit"], "save": "all", "reveal": "always"}
]
```

In Zed, use **zed: open keymap** and add this object to the existing `keymap.json` array:

```json
{
  "context": "Workspace",
  "bindings": {
    "cmd-shift-t": ["task::Spawn", {"task_name": "LeetCode: Test"}],
    "cmd-shift-enter": ["task::Spawn", {"task_name": "LeetCode: Submit"}]
  }
}
```

Shortcuts may conflict with existing bindings; choose alternatives as necessary. Tasks run in Zed's integrated terminal; their current directory does not select the LeetCode workspace. Run `lc open`, edit `solution.py`, then press the test shortcut. Run `lc login` once in a terminal to open a separate browser and save a verified China-site session to macOS Keychain. Then the submit task can read it; Keychain may prompt for permission. Alternatively both credential environment variables must be available to Zed's task process. Login and submission were verified once with a real China-site account; these undocumented interfaces may change.

If `lc` is not on Zed's PATH, replace `"command": "lc"` with the absolute path to the installed executable, e.g. `/Users/you/.local/bin/lc` or `/absolute/path/to/venv/bin/lc`. Find it using `command -v lc` in the shell where it works. Zed's task environment may differ from your shell. Do not place credentials in task definitions. For a deliberately selected non-default workspace, add `["--workspace", "/absolute/path", "test"]` as the test task's args and the same prefix for submit; use a separate task label to avoid ambiguity.
