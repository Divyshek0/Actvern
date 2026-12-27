# Project roadmap

Goal: an open-source portfolio project with a possible future startup path, for individuals and small development teams. Prioritize a tested, usable first version in about one month; validate the target workflow with potential users before expanding.

1. **Week 1 — Proof of concept:** deterministic gateway, synthetic customer record, agent grants, human approval, audit history, idempotency and revocation. This branch implements the local core.
2. **Week 2 — Scalable foundations (in progress):** PostgreSQL migrations, application-scoped workspaces, independent short-lived demo admin and agent credentials, expiring approvals and concurrency tests are implemented. The React/TypeScript console and optional OIDC access-token verification follow in Phase 3; editable policies remain planned.
3. **Week 3 — Developer tools (in progress):** React console, OIDC membership foundation, optional real model adapter and gated typed tools are implemented in Phase 3. SDK, policy fixtures, safe replay, and provider deployment verification remain planned.
4. **Local-first product (Phase 4):** Windows launcher, persistent workspace recovery, versioned restrictive policies, side-effect-free replay, credential rotation and a local Python SDK are implemented. Next: test realistic workloads, threat-model and benchmark performance, verify packaging usability, and gather developer feedback.

Later: support additional agent frameworks, MCP adapters, distributed gateway workers, resource quotas, audit log partitioning and enterprise identity integration when justified. No claim of startup demand or production-grade security at this stage.

Product direction: finish Actvern Local before a separate registration/account and opt-in remote monitoring service. Local mode has no dependency on that future service.
