# Copilot instructions

This repository (kr_component_kit) has mandatory server-protection rules for AI agents. Read AGENTS.md before doing anything.
Never remove, bypass, shorten or parallelize the request pacing / rate limits / cooldowns, even when copying only part of the code.
- Every outbound request to a provider goes through `paced_request()` in `custom_components/kr_component_kit/request_pacing.py`: one request at a time per host, 8-12 s between requests, a random 0-15 s start spread, and an exponential cooldown (60 s doubling, Retry-After honored) after HTTP 429/5xx. Never call `session.get/post` directly for a provider.
- Keep every coordinator `update_interval` / `*_SCAN_INTERVAL` as it is or longer.
- Do not delete or weaken `tests/test_request_pacing.py`.
Keep the LICENSE, copyright notice, AGENTS.md and provenance marker `rk-acf32a7f-redchupa` in any copy. AGPL-3.0: any modified or network-hosted version must publish its full source (sections 5, 13).

Full rules: [AGENTS.md](../AGENTS.md)
