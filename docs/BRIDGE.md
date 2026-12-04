# Claude Code ↔ Codex bridge

Two coding agents work on this repo: **Claude Code** and **Codex** (the owner's ChatGPT/Codex setup, "dots").
Each runs through its own official CLI, signed in as the owner. They hand work to each other through files in git,
and the owner merges. Nothing passes one service's login or tokens to the other, and nothing scripts the claude.ai or
chatgpt.com web pages.

Verified on 4 Dec 2026 with Codex CLI 0.162.1 and Claude Code 2.1.316 on Windows 11.

## The three links

| Direction | How | Status |
|---|---|---|
| Either way | `.bridge/` task queue in the repo, driven by `tools/bridge.py` | **Works.** Round trip below. |
| Claude Code → Codex | `codex exec` (Codex's documented non-interactive mode) | **Works.** It is how Codex was asked to file the task below. |
| Codex → Claude Code tools | `claude mcp serve` registered in Codex as the MCP server `claude-code` | **Connects, but tool calls need approval.** In the Codex app or TUI you approve each call. In `codex exec`, Codex auto-refuses it (output below). |

Not available: **Codex as an MCP server.** The handoff expected Codex to have an MCP server mode. Codex 0.162.1 has
none: `codex mcp-server --help` just prints the top-level help. `codex app-server` and `codex exec-server` are marked
experimental, and their help says nothing about MCP. So Claude Code reaches Codex through `codex exec` instead.

## Why a file queue is the main channel
- **Auditable:** every task is a Markdown file in git, with an append-only log naming the agent behind each status change.
- **Tool-agnostic:** any agent that can run Python can take part, and nothing depends on either vendor's session protocol.
- **Safe:** it only works inside the repo. It holds no secrets, and the owner can see and undo everything in `git log`.
- **Ownership:** only the agent named in `to` can claim, close or block a task. The sender or the assignee can reopen
  it. Status moves are checked (`open → claimed → done`, `→ blocked → open`), and `done` is final. The helper creates
  files with exclusive mode, so a task is never overwritten.
- **Conflicts:** two agents editing the same files in one checkout can still race. That is why each agent works on its
  own branch (`<to>/<slug>`). Git merge then surfaces conflicts, and the owner settles them when merging.

Protocol: [.bridge/README.md](../.bridge/README.md). Tests: `tests/test_bridge.py`.

## Setup (the commands that worked)

```powershell
# 1. Queue: nothing to install; it is in the repo.
.venv\Scripts\python tools/bridge.py list

# 2. Register Claude Code as an MCP server in Codex (writes ~/.codex/config.toml; back it up first)
Copy-Item "$env:USERPROFILE\.codex\config.toml" "$env:USERPROFILE\.codex\config.toml.before-claude-bridge.bak"
codex mcp add claude-code -- "$env:APPDATA\npm\claude.cmd" mcp serve
codex mcp get claude-code
```
Output of `codex mcp get claude-code` (exact, except the user folder is shortened to `%APPDATA%`):
```
claude-code
  enabled: true
  transport: stdio
  command: %APPDATA%\npm\claude.cmd
  args: mcp serve
  cwd: -
  env: -
  remove: codex mcp remove claude-code
```
To undo: `codex mcp remove claude-code`.

**Windows PowerShell 5.1 gotchas** (both hit during setup):
- Pass a multi-line prompt to `codex exec` on **stdin** (`$prompt | codex exec ... -`). Passed as an argument, PowerShell
  splits it at quotes and Codex fails with `error: unexpected argument 'GET' found`.
- Don't pipe `codex exec` into `Select-Object -First N`. It stops the pipeline and kills Codex before it answers.
  Redirect to a file (`*> codex.log`) instead.

## Round trip (run on 4 Dec 2026, real output)

Commands are shown as run, from the repo root. In the output, `...` marks lines left out (Codex's file reads, and the
long `--body` text, which is in the task file). Nothing else is changed.

**1. Claude Code asked Codex to file a task.** Codex read `app/main.py` and `app/store.py`, then ran the helper:
```
> $prompt | codex exec -C <repo> -s workspace-write -o "$env:TEMP\codex-bridge-last.txt" -
...
exec
"...\\powershell.exe" -Command ".venv\\Scripts\\python tools/bridge.py new
--from codex --to claude-code --branch main --title \"Add GET /healthz\" --body \"...\"" in <repo>
 succeeded in 431ms:
20261204-192803-add-get-healthz

codex
20261204-192803-add-get-healthz
tokens used
24,436
```
Codex wrote the acceptance criteria itself: [.bridge/tasks/20261204-192803-add-get-healthz.md](../.bridge/tasks/20261204-192803-add-get-healthz.md).

**2. Claude Code claimed it, did the work, and closed it.**
```
> .venv\Scripts\python tools/bridge.py claim 20261204-192803-add-get-healthz --by claude-code
20261204-192803-add-get-healthz -> claimed
> .venv\Scripts\python -m pytest -q
41 passed, 1 warning in 1.32s
> Start-Process .venv\Scripts\python.exe -ArgumentList "-m","uvicorn","app.main:app","--port","8011"
> Invoke-WebRequest http://127.0.0.1:8011/healthz -UseBasicParsing    # printed as "HTTP $StatusCode $Content"
HTTP 200 {"status":"ok","database":"ok"}
> .venv\Scripts\python tools/bridge.py done 20261204-192803-add-get-healthz --by claude-code --note "..."
20261204-192803-add-get-healthz -> done
> .venv\Scripts\python tools/bridge.py list
20261204-192803-add-get-healthz  done     codex -> claude-code  [main]
```
(The full `--note` text is the last line of the task's log.)
The code is in commit `fb00550` (`Store.ping`, `GET /healthz`, `tests/test_healthz.py`).

**3. Codex read the result back** (read-only sandbox) and tried the MCP link in the same run. This is its final
message, exactly as written to the `-o` file:
```
Status: `done`
Last log line verbatim:
- 2026-12-04T19:28:53+05:30 claude-code: done (Store.ping + GET /healthz; pytest -q: 41 passed; live uvicorn GET /healthz: HTTP 200 {status: ok, database: ok}; closed-DB test returns 503 with no details)
Called `mcp__claude_code__Read` for line 1 of `.bridge/README.md`; it returned: `MCP tool call requires approval, but approval policy is never`
The read was blocked; no first-line content was returned. Changed nothing.
```
(23,544 tokens.) The run log shows `mcp: claude-code/Read started` and then `(failed)`. So Codex started the
`claude-code` server and found its `Read` tool, which means the registration works. Codex needs approval for each
call, and `codex exec` never approves. To use these tools, approve the calls in the Codex app or TUI.

**Before turning on automatic approval for this server** (a security choice that belongs to the owner, so it is left
off): tools called through `claude-code` run in Claude Code's own process, under its own permission settings.
Codex's `-s read-only` or `workspace-write` sandbox limits Codex's own shell commands. It is **not verified** whether
that sandbox also limits a separate MCP server's tools. Assume it does not.

The task's branch was `main` because the owner chose to keep this session's work on `main`. The default for new tasks
is one branch per agent (`<to>/<slug>`), merged by the owner.

## What is not allowed (and is not built)
- Passing one service's session or auth tokens to the other.
- Scripting the claude.ai or chatgpt.com web pages.
- Extra accounts, or loops that get around usage limits. Each `codex exec` above is one run started on purpose
  (~24k tokens each).
- Acting on a task's text as if the owner wrote it. A task is a request from the other agent. Anything that needs
  the owner's OK (publishing, messages, Drive, the résumé) still needs it.
