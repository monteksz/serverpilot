## What changed

<!-- one paragraph, and the issue link if any -->

Closes #

## How it was verified

- [ ] `make test` (backend + agent + web) passes
- [ ] Exercised against a real agent and/or SSH host (describe below)
- [ ] Screenshots attached for UI changes

```
paste the command output that proves it works
```

## Safety checklist

- [ ] No new path executes arbitrary shell commands
- [ ] Mutating operations stay approval-gated and are verified afterwards
- [ ] No secrets in code, logs, API responses or screenshots
- [ ] Frontend types (`web/lib/types.ts`) match the API contract
- [ ] Migrations included if the schema changed
