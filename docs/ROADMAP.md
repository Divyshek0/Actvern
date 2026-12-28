# Project roadmap

Goal: an open-source portfolio project with a possible future startup path, for individuals and small development teams. Prioritize a tested, usable first version in about one month; validate the target workflow with potential users before expanding.

1. **Week 1 — Proof of concept:** deterministic gateway, synthetic customer record, agent grants, human approval, audit history, idempotency and revocation. This branch implements the local core.
2. **Week 2 — Scalable foundations (in progress):** PostgreSQL migrations, application-scoped workspaces, independent short-lived demo admin and agent credentials, expiring approvals and concurrency tests are implemented. The React/TypeScript console and optional OIDC access-token verification follow in Phase 3; editable policies remain planned.
3. **Week 3 — Developer tools (in progress):** React console, OIDC membership foundation, optional real model adapter and gated typed tools are implemented in Phase 3. SDK, policy fixtures, safe replay, and provider deployment verification remain planned.
4. **Local-first product (Phases 4–8):** Windows launcher, persistent workspace recovery, versioned restrictive policies, side-effect-free replay, credential rotation, a local Python SDK, MCP integration, runtime budgets, protected bootstrap credentials, and signed audit evidence are implemented.
5. **Phase 9 — validation and packaging:** a scoped threat model and bounded local gateway benchmark are available. Next: run the benchmark against disposable SQLite and PostgreSQL instances under recorded conditions, verify the Windows install on a clean account, and gather developer feedback. These checks do not establish production readiness.

6. **Phase 10 — Policy regression checks and request traces.** Saved cases, status restrictions, decision explanations, SDK checkpoint lookup, local audit timings and offline scenarios are implemented. Next steps include broader parameter coverage and framework-specific checkpoint adapters.

7. **Phase 11 — Local failure and recovery exercises.** See the [validation guide](LOCAL_VALIDATION.md) for the offline lab, prepared SDK requests, mixed workloads and synthetic connector drill. Next, observe a developer completing a recovery unaided, measure longer workloads under controlled resource limits and review upgrade compatibility with a real schema change.

8. **Phase 12 — Disposable file workflow.** [Real local list, read and approved create](FILE_DEMO.md) exercise the gateway, SDK and stdio bridge. Keep the demo confined to temporary data while evaluating OS isolation and trustworthy external receipts.

9. **Phase 13 — Observable operator walkthrough.** The [disposable dashboard](OPERATOR_DEMO.md) separates scripted or interactive proposals from a human decision and shows scoped verification. Unknown effects remain unresolved pending independent evidence.

10. **Phase 14 — Foreground local app preview.** [Actvern Local](LOCAL_APP.md) pairs a browser to a synthetic SQLite workspace. Next, verify native lifecycle and permissions across OS versions before assessing signed per-platform bundles.

11. **Phase 15 — Desktop preview.** The [native launcher and package builder](DESKTOP.md) reuse the disposable local runtime. Verify the new macOS, Linux and Windows builds before distribution and signing work.

The current MCP bridge uses local stdio. Any future remote proxy should require per-client consent and authorization before forwarding calls.

Product direction: finish Actvern Local before a separate registration/account and opt-in remote monitoring service. Local mode has no dependency on that future service.
