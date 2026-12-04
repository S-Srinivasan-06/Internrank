"""File-based task queue shared by Claude Code and Codex (see docs/BRIDGE.md).

Each task is one Markdown file, .bridge/tasks/<id>.md, with front matter:

    ---
    id: 20261204-153000-add-healthz
    from: codex
    to: claude-code
    status: open            # open | claimed | done | blocked
    branch: claude-code/add-healthz
    created: 2026-12-04T15:30:00+05:30
    ---

followed by the task text and an append-only "## Log" section. Every status change
adds a log line naming the agent, so the history of a task stays in git.

Usage (from the repo root):
    python tools/bridge.py new --from codex --to claude-code --title "..." [--branch B] [--body TEXT]
    python tools/bridge.py list [--to AGENT] [--status STATUS]
    python tools/bridge.py claim ID --by AGENT
    python tools/bridge.py done ID --by AGENT [--note TEXT]
    python tools/bridge.py block ID --by AGENT --note TEXT
    python tools/bridge.py reopen ID --by AGENT [--note TEXT]
    python tools/bridge.py show ID
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / ".bridge"
FIELDS = ("id", "from", "to", "status", "branch", "created")
STATUSES = ("open", "claimed", "done", "blocked")
# allowed transitions: current status -> statuses it may move to
TRANSITIONS = {
    "open": {"claimed", "blocked"},
    "claimed": {"done", "blocked", "open"},
    "blocked": {"open"},
    "done": set(),
}
AGENT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


class BridgeError(Exception):
    pass


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:40].rstrip("-") or "task"


def check_agent(name: str) -> str:
    if not AGENT_RE.match(name):
        raise BridgeError(f"agent name {name!r} must be lowercase letters, digits or '-' (e.g. codex, claude-code)")
    return name


def task_path(root: Path, task_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]+", task_id):
        raise BridgeError(f"bad task id {task_id!r}")
    return root / "tasks" / f"{task_id}.md"


def parse(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise BridgeError("task file has no front matter")
    meta = {}
    for line in m.group(1).splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    missing = [f for f in FIELDS if f not in meta]
    if missing:
        raise BridgeError(f"front matter is missing {', '.join(missing)}")
    return meta, m.group(2)


def render(meta: dict, body: str) -> str:
    head = "\n".join(f"{k}: {meta[k]}" for k in FIELDS)
    return f"---\n{head}\n---\n{body}"


def read(root: Path, task_id: str) -> tuple[dict, str]:
    path = task_path(root, task_id)
    if not path.exists():
        raise BridgeError(f"no task {task_id}")
    return parse(path.read_text(encoding="utf-8"))


def new(root: Path, sender: str, to: str, title: str, branch: str = "", body: str = "") -> str:
    check_agent(sender), check_agent(to)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    task_id = f"{stamp}-{slugify(title)}"
    meta = {"id": task_id, "from": sender, "to": to, "status": "open",
            "branch": branch or f"{to}/{slugify(title)}", "created": now()}
    text = f"\n# {title}\n\n{body.strip()}\n\n## Log\n- {meta['created']} {sender}: created, assigned to {to}\n"
    (root / "tasks").mkdir(parents=True, exist_ok=True)
    with open(task_path(root, task_id), "x", encoding="utf-8", newline="\n") as f:  # "x": never overwrite
        f.write(render(meta, text))
    return task_id


def move(root: Path, task_id: str, agent: str, status: str, note: str = "") -> dict:
    check_agent(agent)
    meta, body = read(root, task_id)
    current = meta["status"]
    if status not in TRANSITIONS.get(current, set()):
        raise BridgeError(f"cannot move {task_id} from {current} to {status}")
    # ownership: only the assignee works a task; the sender may also reopen it
    allowed = {meta["to"], meta["from"]} if status == "open" else {meta["to"]}
    if agent not in allowed:
        raise BridgeError(f"{task_id} is assigned to {meta['to']}; {agent} cannot move it to {status}")
    meta["status"] = status
    line = f"- {now()} {agent}: {status}" + (f" ({note})" if note else "")
    body = body.rstrip("\n") + "\n" + line + "\n"
    task_path(root, task_id).write_text(render(meta, body), encoding="utf-8", newline="\n")
    return meta


def tasks(root: Path, to: str | None = None, status: str | None = None) -> list[dict]:
    out = []
    for path in sorted((root / "tasks").glob("*.md")):
        meta, _ = parse(path.read_text(encoding="utf-8"))
        if (to is None or meta["to"] == to) and (status is None or meta["status"] == status):
            out.append(meta)
    return out


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    p = argparse.ArgumentParser(prog="bridge", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("--from", dest="sender", required=True)
    n.add_argument("--to", required=True)
    n.add_argument("--title", required=True)
    n.add_argument("--branch", default="")
    n.add_argument("--body", default="")
    ls = sub.add_parser("list")
    ls.add_argument("--to")
    ls.add_argument("--status", choices=STATUSES)
    sh = sub.add_parser("show")
    sh.add_argument("id")
    for name in ("claim", "done", "block", "reopen"):
        s = sub.add_parser(name)
        s.add_argument("id")
        s.add_argument("--by", required=True)
        s.add_argument("--note", default="", required=(name == "block"))
    a = p.parse_args(argv)
    try:
        if a.cmd == "new":
            print(new(root, a.sender, a.to, a.title, a.branch, a.body))
        elif a.cmd == "list":
            for m in tasks(root, a.to, a.status):
                print(f"{m['id']}  {m['status']:<8} {m['from']} -> {m['to']}  [{m['branch']}]")
        elif a.cmd == "show":
            print(task_path(root, a.id).read_text(encoding="utf-8"), end="")
        else:
            status = {"claim": "claimed", "done": "done", "block": "blocked", "reopen": "open"}[a.cmd]
            meta = move(root, a.id, a.by, status, a.note)
            print(f"{meta['id']} -> {meta['status']}")
    except BridgeError as e:
        print(f"bridge: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
