# Contributing to OpenAuteur

Thanks for helping. The short version:

- **Run it:** see [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). Mock mode needs no GPU or models.
- **Tests (keep them green):** `cd backend && python -m pytest`, then `cd frontend && npx tsc -b && npx vitest run && npm run build`.
- **Contracts first:** `shared/` is the source of truth. A change to the timeline, plan or settings updates `shared/*.json`, `backend/models/*.py`, `frontend/src/types/*.ts` and `shared/README.md` together.
- **Approval gate:** nothing renders before `POST /api/plan/approve`. Tools and the MCP server must respect it.
- **Cross-platform:** `pathlib.Path` for paths, argument lists for subprocesses (never `shell=True`), no hard-coded OS paths.
- **Local first, no secrets:** API keys live only in the OS keychain, never in settings, logs or git.
- **Downloads:** anything that downloads models or packages must start from a user's confirmed click.
- **Progress log:** note finished work in [docs/PROGRESS.md](docs/PROGRESS.md).

The full architecture rules are in [CLAUDE.md](CLAUDE.md).
