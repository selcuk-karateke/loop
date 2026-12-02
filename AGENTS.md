# Agent notes — Loop

## Architecture vision (binding)

Long-term content pipelines: **shared core + thin platform adapters**.

1. Shared asset/metadata model feeding YouTube, Instagram, Spotify.
2. Upload interface per platform — no direct platform API calls in the core.
3. One job runner — one status and one debug surface for all pipelines.

**Do not force Project Zero into Loop.** Steal ideas only. Convergence = shared core, not a merge of the two apps.

Details: `.cursor/rules/shared-content-core.mdc`, `docs/architecture-shared-core.md`.
