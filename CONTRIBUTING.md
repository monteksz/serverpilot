# Contributing to ServerPilot

Thanks for helping. This project cares about two things above all: **nothing is claimed that is not
tested**, and **no feature weakens the execution safety rail**.

## Getting set up

```bash
git clone <your fork>
cd serverpilot
make dev          # installs backend + agent + web dependencies, prints next steps
make up           # docker compose (postgres, redis, api, worker, scheduler, dashboard)
make test         # backend + agent + web test suites
```

A PostgreSQL instance is required for the backend tests (`tests/conftest.py` reads
`SERVERPILOT_TEST_DATABASE_URL`, default `postgresql+asyncpg://postgres:testpostgres@localhost:55432/serverpilot_test`).

## Workflow

1. Open an issue describing the problem before large changes.
2. Branch from `main`: `feat/…`, `fix/…`, `docs/…`.
3. Keep commits focused; conventional-commit subjects are preferred.
4. Add tests with the change — a bug fix without a regression test will be sent back.
5. Run `make lint test` and make sure it is green.
6. Open a pull request using the template; describe what you verified and how.

## Adding a new management operation

Order matters — all five steps are required, and the pull request is rejected if any is missing:

1. `backend/serverpilot/operations.py` — add an `OperationSpec` with a strict Pydantic params model
   (validate every string with a regex; never interpolate user input into a shell), permission,
   transports, timeout and `mutating` flag.
2. `agent/serverpilot_agent/operations.py` — implement the handler; raise `OperationError` on failure.
   No `shell=True`, no user-controlled argv beyond validated names.
3. `backend/serverpilot/transports/ssh.py` — implement the SSH path (or explicitly exclude the
   operation from `SSH_CAPABILITIES`). Prefer the Python probe scripts in `remote_scripts.py`.
4. Add verification: extend `SSHTransport.verify` and/or `READ_OP_FOR_MUTATION` in
   `services/execution.py` so the result is read back from the host.
5. Tests: params validation (including a malicious name), happy path through the unified layer, and a
   failure path.

## Coding standards

* Python: type annotations everywhere, `from __future__ import annotations`, async I/O, no blocking
  calls on the event loop, errors are logged rather than swallowed.
* Frontend: TypeScript strict, no `any` unless justified, every control must do something real, and
  every panel needs loading / empty / error states.
* Never commit secrets, `.env` files, database dumps or captured credentials.
* Keep the API contract and the frontend types (`web/lib/types.ts`) in sync in the same commit.

## Reporting security issues

See `SECURITY.md`. Do not open a public issue for a vulnerability.
