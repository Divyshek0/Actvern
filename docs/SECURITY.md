# Security boundaries of the workspace prototype

Default launches use synthetic records and local mock actions. The optional [disposable file connector](FILE_DEMO.md) accesses real files inside one operator-provisioned temporary workspace. Its directory checks cannot contain a hostile local writer. The gateway and tightly bounded tools execute in the same process. The optional model adapter sends submitted prompts and synthetic results to the configured model provider. Do not expose the app to the internet or connect production systems.

## Current safeguards

- Bootstrap credential is a local-root capability: it can create/list workspace metadata, bind OIDC identities and recover local administrator access. It cannot directly read workspace requests, approve actions or query audit history. Anyone with it can issue a new local admin credential; protect it accordingly.
- Independent workspace-admin and agent tokens are randomly generated and stored as SHA-256 digests only; responses are marked no-store. Token rotation and local administrator recovery are now explicit, audited operations. Recovery revokes prior local admin sessions.
- Workspace-administrator tokens expire in 24 hours; agents default to one hour, maximum one day.
- All workspace-owned requests audit and customer operations authenticate and scope server-side queries. Composite database foreign keys prevent cross-workspace relationships.
- Pending request payloads are immutable. Approvals are scoped to the owning workspace and request; they expire after five minutes. Expired pending requests are denied when a resolution is attempted.
- Revocation, expiry, grant and policy-version checks are repeated at execution of a held request.
- Transactions and row locks guard duplicate concurrent action keys and approvals for the synthetic database operation. That does not provide exactly-once external actions, which are out of scope.
- Audit rows are transactional, not immutable against a database administrator; real secrets and private data are not supported.

## Phase 3 integration safeguards

- The model adapter is disabled by default. Only server-side configuration supplies provider credentials; the dashboard does not store them. A bounded two-call tool loop routes known, validated tool calls through the gateway. The model cannot approve its own held actions.
- Real UTC time and arithmetic are scoped tools; the model adapter has no filesystem or arbitrary execution tools.
- OIDC access-token verification uses an allowlisted RS256 algorithm, trusted JWKS, issuer, audience, expiry and a required API scope. Workspace memberships bind to issuer + subject, never to a self-asserted email address.
- Actvern sessions are bounded by the external token expiry, and revoking a membership revokes its existing sessions. React uses authorization code + PKCE. OIDC configuration and a live provider security review are still required.

## Outstanding work

External identity-provider deployment and end-to-end sign-in verification, refresh/recovery and local administrator management, PostgreSQL row-level security or equivalent independent enforcement, asynchronous approval expiry, durable outbox/reconciliation for actual external effects, rate limits, real secret stores, explicit tenant threat model, TLS, secure deployment and independent security review. Do not rely on model-generated text as permission. Policy Studio is restrictive-only, versioned, and simulation never executes tools. Pending authorizations are bound to both policy version and credential epoch.

The development Compose database binds to loopback only and uses a sample password. Configure a properly managed isolated database before any non-local use.
