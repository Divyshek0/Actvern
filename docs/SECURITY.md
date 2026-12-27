# Security boundaries of the local prototype

Only synthetic records and local mock actions exist. The gateway and mock tool are in one process, and there is no external connector. The demo is designed to teach deterministic authorization and approval enforcement, not to protect a live production system.

- Use a random administrator bearer credential; never commit it or share the database.
- Agent tokens are generated randomly and persisted only as SHA-256 hashes.
- Agent authentication and administrator authentication are separate.
- Pending request payloads are immutable; approvals are linked to a specific request ID.
- Requests fail closed if an operation is outside the set of grants or policy.
- Revocation is rechecked before executing a pending request.
- Audit rows are transactional, but not immutable against a database administrator.
- The application is single-tenant and intentionally loopback-only; it does not provide TLS termination, user SSO, real tenant isolation, production secrets management, rate limiting, token expiry, approval expiry, or external tool idempotency.

Do not expose this prototype to the internet. Before handling real data or connecting real tools, introduce mature authentication and secret management, independent security reviews, tenant isolation, strict access controls, time-bound approvals, safe storage/retention policies, and appropriate network isolation. The product must never rely on model-generated text as proof of permission.
