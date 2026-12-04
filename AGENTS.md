# Notes for coding agents (Codex, Claude Code)

- Read `HANDOFF.md` first: ground rules, setup and the open tasks.
- Hand work to the other agent through `.bridge/` (see `.bridge/README.md` and `docs/BRIDGE.md`).
- Commit as the owner only, with no AI trailers:
  `git -c user.name="Srinivasan" -c user.email="srinivasansubr2006@gmail.com" commit ...`
- This repo is public. Never commit `.env`, keys, databases, or anything from the owner's résumé.
- Tests: `.venv\Scripts\python -m pytest -q`.
