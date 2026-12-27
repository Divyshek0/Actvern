# Security boundaries of the workspace prototype

Actvern handles only synthetic records and local mock actions. The gateway and mock tool execute in the same process. Do not expose the app to the internet or connect production systems.

## Current safeguards

- Bootstrap credential is used only to create workspaces, not read or administer their data.
- Independent workspace-admin and agent tokens are randomly generated and stored as SHA-256 digests only; responses are marked no-store. No token renewal/recovery is available.
- Workspace-administrator tokens expire in 24 hours; agents default to one hour, maximum one day.
- All workspace-owned requests audit and customer operations authenticate and scope server-side queries. Composite database foreign keys prevent cross-workspace relationships.
- Pending request payloads are immutable. Approvals are scoped to the owning workspace and request; they expire after five minutes. Expired pending requests are denied when a resolution is attempted.
- Revocation, expiry, grant and policy-version checks are repeated at execution of a held request.
- Transactions and row locks guard duplicate concurrent action keys and approvals for the synthetic database operation. That does not provide exactly-once external actions, which are out of scope.
- Audit rows are transactional, not immutable against a database administrator; real secrets and private data are not supported.

## Outstanding work

Mature identity provider integration, refresh/recovery and administrator revocation, PostgreSQL row-level security or equivalent independent enforcement, asynchronous approval expiry, durable outbox/reconciliation for actual external effects, rate limits, real secret stores, explicit tenant threat model, TLS, secure deployment and independent security review. Do not rely on model-generated text as permission.

The development Compose database binds to loopback only and uses a sample password. Configure a properly managed isolated database before any non-local use.
