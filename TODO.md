# Security TODOs

## Critical / High Priority
- [x] **[SECRET EXPOSURE]** Beszel agent `TOKEN` and `KEY` moved to `beszel/.env` (template: `beszel/env.example`) and the old `docker-compose.yml.bak` deleted (December 2026). Not rotated: a search of this repo's history found no commit containing the token.
- [ ] **[RISK]** `open-webui` is using `:main` tag. Pin to a specific release version (e.g., `:0.3.x`).
- [ ] **[RISK]** `uptime-kuma` uses `/var/run/docker.sock:ro`. Investigate alternative, less-privileged monitoring methods (e.g., HTTP monitoring).

## Hardening & Best Practices
- [ ] **[TAGGING]** Audit and pin all services using `:latest` or unstable tags to specific version numbers.
- [ ] **[RESOURCE LIMITS]** Implement `deploy.resources.limits` for all services to prevent resource exhaustion.
- [ ] **[PRIVILEGE]** Enforce non-root user execution (`user: ...`) for all containers, or migrate to rootless image variants where available (e.g., `homebox-rootless`).
- [ ] **[CLEANUP]** Audit `mealie/docker-compose.yml` and remove/properly manage the hardcoded dummy API key.
