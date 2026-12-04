import pytest

from tools import bridge


def test_round_trip(tmp_path):
    tid = bridge.new(tmp_path, "codex", "claude-code", "Add healthz endpoint", body="Return 200.")
    assert [t["id"] for t in bridge.tasks(tmp_path, to="claude-code", status="open")] == [tid]
    bridge.move(tmp_path, tid, "claude-code", "claimed")
    meta = bridge.move(tmp_path, tid, "claude-code", "done", "merged in abc123")
    assert meta["status"] == "done"
    meta, body = bridge.read(tmp_path, tid)
    assert meta["branch"] == "claude-code/add-healthz-endpoint"
    log = body.split("## Log")[1].strip().splitlines()
    # each line: "- <timestamp> <agent>: <event>"
    assert [line.split(" ", 2)[2] for line in log] == [
        "codex: created, assigned to claude-code", "claude-code: claimed", "claude-code: done (merged in abc123)"]


def test_only_the_assignee_can_claim(tmp_path):
    tid = bridge.new(tmp_path, "codex", "claude-code", "x")
    with pytest.raises(bridge.BridgeError, match="assigned to claude-code"):
        bridge.move(tmp_path, tid, "codex", "claimed")


def test_only_the_assignee_closes_and_the_sender_may_reopen(tmp_path):
    tid = bridge.new(tmp_path, "codex", "claude-code", "x")
    bridge.move(tmp_path, tid, "claude-code", "claimed")
    for agent, status in (("codex", "done"), ("codex", "blocked"), ("dots", "open")):
        with pytest.raises(bridge.BridgeError, match="cannot move"):
            bridge.move(tmp_path, tid, agent, status)
    assert bridge.move(tmp_path, tid, "codex", "open")["status"] == "open"   # sender takes it back


def test_illegal_transitions_are_refused(tmp_path):
    tid = bridge.new(tmp_path, "codex", "claude-code", "x")
    with pytest.raises(bridge.BridgeError, match="from open to done"):
        bridge.move(tmp_path, tid, "claude-code", "done")
    bridge.move(tmp_path, tid, "claude-code", "claimed")
    bridge.move(tmp_path, tid, "claude-code", "done")
    with pytest.raises(bridge.BridgeError, match="from done to open"):
        bridge.move(tmp_path, tid, "claude-code", "open")


def test_bad_agent_and_id_rejected(tmp_path):
    with pytest.raises(bridge.BridgeError):
        bridge.new(tmp_path, "Codex Agent", "claude-code", "x")
    with pytest.raises(bridge.BridgeError, match="bad task id"):
        bridge.read(tmp_path, "../../etc/passwd")


def test_cli_block_requires_note(tmp_path, capsys):
    tid = bridge.new(tmp_path, "claude-code", "codex", "x")
    with pytest.raises(SystemExit):
        bridge.main(["block", tid, "--by", "codex"], root=tmp_path)
    assert bridge.main(["block", tid, "--by", "codex", "--note", "needs a key"], root=tmp_path) == 0
    assert "blocked" in capsys.readouterr().out
