# The two repositories

Holocyte lives in two places. Read this before pushing anything, and before adding a file that
names a host, an address or an account.

| | Private (this one) | Public |
| --- | --- | --- |
| Where | `Aseamann/holocyte` | `Aseamann/holocyte-public` |
| Holds | everything: code, scenes, operational and deployment notes, agent skills | the project only |
| History | the real commit history | one snapshot commit per refresh |
| Work happens | here | never here |

## Why it is split

Publishing a repository publishes its whole history, not just its current files. This repository's
history contains infrastructure detail from before it was scrubbed: a tailnet name, an SSH user, a
LAN address and the home public address. Rewriting that history would break every existing clone,
so the public release is a fresh snapshot with no history instead.

## What is left out of the public snapshot

`docs/STATUS.md`, `docs/PUBLIC_LAUNCH.md`, `docs/HOSTING.md`, `docs/DEPLOY.md`, `docs/HANDOFF.md`,
`CLAUDE.md`, `AGENTS.md` and `.claude/`. These are operational and agent-facing, not part of the
project, and several name infrastructure.

## Refreshing the public repository

```bash
scripts/publish_public.sh ~/work/holocyte-public   # clone of Aseamann/holocyte-public
```

It copies tracked files only, so nothing gitignored (such as `deploy/site/.env`) can be included,
applies the exclusions above, and refuses to publish if any private pattern survives. Review the
diff it prints, then commit and push from that clone.

## Rules for both

- Never hard-code a host, tailnet name, LAN address or account. Take them from the environment:
  `HOLOCYTE_HOST`, `HOLOCYTE_TAILNET_IP`.
- `.publish-private` (gitignored) lists the patterns that `publish_public.sh` refuses to publish, one per line.
  Never write them into a tracked file.
- `.tracker-redact` (gitignored) holds strings stripped from the generated `docs/TRACKER.md`. Add
  to it rather than editing the generated file.
- `deploy/site/.env` is never committed, in either repository.
