# Project roadmap

Actvern is a local proof of concept for individual developers and small teams. This page records delivered milestones and remaining validation work.

1. **Phase 1 — Gateway.** Synthetic records, grants, human approval, audit history, idempotency and revocation.
2. **Phase 2 — Storage.** Workspace-scoped access, PostgreSQL migrations, expiring credentials and concurrency tests.
3. **Phase 3 — Developer tools.** React console, optional OIDC integration and guarded model adapter.
4. **Local-first product (Phases 4–8):** Windows launcher, persistent workspace recovery, versioned restrictive policies, side-effect-free replay, credential rotation, a local Python SDK, MCP integration, runtime budgets, protected bootstrap credentials, and signed audit evidence are implemented.
5. **Phase 9 — validation and packaging:** a scoped threat model and bounded local gateway benchmark are available. [Mixed workload reports](reports/phase-11/) cover disposable SQLite and PostgreSQL. Clean-account installation and developer feedback remain open. These checks do not establish production readiness.

6. **Phase 10 — Policy regression checks and request traces.** Saved cases, status restrictions, decision explanations, SDK checkpoint lookup, local audit timings and offline scenarios are implemented. Next steps include broader parameter coverage and framework-specific checkpoint adapters.

7. **Phase 11 — Local failure and recovery exercises.** See the [validation guide](LOCAL_VALIDATION.md) for the offline lab, prepared SDK requests, mixed workloads and synthetic connector drill. Next, observe a developer completing a recovery unaided, measure longer workloads under controlled resource limits and review upgrade compatibility with a real schema change.

8. **Phase 12 — Disposable file workflow.** [Real local list, read and approved create](FILE_DEMO.md) exercise the gateway, SDK and stdio bridge. Keep the demo confined to temporary data while evaluating OS isolation and trustworthy external receipts.

9. **Phase 13 — Observable operator walkthrough.** The [disposable dashboard](OPERATOR_DEMO.md) separates scripted or interactive proposals from a human decision and shows scoped verification. Unknown effects remain unresolved pending independent evidence.

10. **Phase 14 — Foreground local app preview.** [Actvern Local](LOCAL_APP.md) pairs a browser to a synthetic SQLite workspace. Next, verify native lifecycle and permissions across OS versions before assessing signed per-platform bundles.

11. **Phase 15 — Desktop preview.** The [native launcher and package builder](DESKTOP.md) reuse the disposable local runtime. The Windows and Linux preview builds passed their CI smoke tests. Verify macOS and test on clean machines before distribution.

The current MCP bridge uses local stdio. Any future remote proxy should require per-client consent and authorization before forwarding calls.

Product direction: finish Actvern Local before a separate registration/account and opt-in remote monitoring service. Local mode has no dependency on that future service.
