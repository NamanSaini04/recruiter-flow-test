# Repository engineering instructions

- Before every independent coding task, verify the repository, intended development branch `codex/phase1-completion`, HEAD, working-tree state, and current remote branch head. If the remote cannot be checked or the checkout differs, report it and preserve existing work; do not silently develop against another branch. Never develop against `main`.
- Inspect relevant implementation and tests before changing them. Continue the existing application; preserve existing behavior, tests, and more specific instructions such as `frontend/AGENTS.md`.
- AI recommends; humans decide. Never fabricate evidence, conceal missing evidence, or automate final hiring decisions.
- Preserve authentication, authorization, ownership, row-level security, privacy, and other security controls. Use fictional data and isolated local development settings. Never expose credentials or real candidate information.
- Do not modify live Supabase data, deploy to Railway, push, merge branches, or change the GitHub default branch without explicit approval. Do not overwrite existing work. Inspect migrations and use a dedicated test environment for integration checks.
- Explain significant technical decisions, test results, and limitations clearly. Distinguish code present from behavior verified in a deployed environment. Do not rely on the README as an authoritative implementation status without checking source.
