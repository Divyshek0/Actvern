# Actvern Local threat model

Status: design review for the local proof of concept. This document records
trust boundaries and known risks; it is not an independent security assessment
or a claim that Actvern is safe for production use.

## Scope and assumptions

Actvern runs on one developer's machine, bound to loopback, with a local
SQLite database by default. Its tools operate on synthetic records and bounded
values. The optional model adapter sends prompts and synthetic tool results to
the configured provider. The administrator and operator are trusted to protect
their own Windows account and bootstrap credential. This model excludes public
deployment, hostile co-tenants, real customer data, production secrets, and
untrusted tools with external side effects.

## Assets

- Bootstrap credential and its DPAPI-protected local copy.
- Workspace administrator and agent credentials, including their grants,
  expiry, revocation state, and workspace association.
- Workspace policies, runtime pause state, pending approvals, and synthetic
  records.
- Audit history, signing key, signed evidence, and the independently recorded
  public-key fingerprint.
- Availability and integrity of the local database and its recovery copies.
- Prompts and synthetic results sent to an optional model provider.

## Trust boundaries

1. **Browser to local API:** the browser is untrusted input. Host and origin
   checks, request-size limits, validation, and server-side authorization
   apply; browser state and hidden controls are not authority.
2. **Agent or MCP client to gateway:** callers may be buggy or malicious.
   Agent tokens scope identity, while the gateway rechecks current grants,
   policy, pause state, budgets, and approval state for each operation.
3. **Model provider to gateway:** model output is untrusted. Only known,
   validated tool envelopes are accepted, and each tool call goes through the
   ordinary gateway. The model cannot approve a held operation.
4. **Application to database and filesystem:** local administrators and
   processes running as the same Windows user can access or alter local state.
   DPAPI does not protect against malware or another process under that user.
5. **Local root to signed evidence:** the bootstrap operator can create new
   signing identities by replacing the credential. A signature authenticates
   an export against a separately trusted fingerprint; it does not establish
   that the source database was honest before signing.

## Threats and current treatment

| Threat | Current treatment | Remaining exposure |
| --- | --- | --- |
| Stolen or replayed agent credential | Scoped, hashed, expiring credentials; rotation and revocation; per-request authorization | Malware or another process under the same account can read a token from client configuration or memory |
| Cross-workspace access | Workspace-scoped queries, composite foreign keys, separate admin credentials | PostgreSQL row-level security is not enabled; one application/database compromise can cross workspace boundaries |
| Prompt injection or malicious model output | Fixed typed tool set; bounded loop; gateway checks each action; no arbitrary shell, filesystem, or network tool | Provider sees submitted prompts/results; model calls can incur cost; provider compromise and data handling are outside this app's control |
| Approval tampering or stale authorization | Immutable pending payload; expiry; policy, credential, and runtime epoch rechecks | Approval is still a local administrator decision; UI deception or a compromised admin session can cause approval |
| Duplicate or concurrent requests | Idempotency keys, transactions, database locks, and workspace budgets | Exactly-once behavior for external effects is not provided; external tools are out of scope |
| Audit alteration or misleading evidence | Transactional audit records and signed exports | A database administrator can alter history; bootstrap operator can sign a new history; timestamps are not externally certified |
| Resource exhaustion | Body limits, bounded model loop, concurrency cap, and per-workspace fixed-minute budgets | Limits are process/database scoped as documented and are not token or money budgets; slow or hostile local clients can still consume resources |
| Local credential or database theft | Current-user DPAPI storage, hashed application tokens, private local data directory | Same-user malware, unlocked account access, backup copies, and disk remnants remain exposed |
| Malicious remote exposure | Loopback-only launcher and origin/host checks | Reverse proxy/TLS/public deployment is unsupported; network exposure outside this model is unsafe |

## Out of scope

Public or multi-tenant hosting, TLS termination, hostile operating-system
users, arbitrary plugins, real-world side effects, data residency, compliance
certification, external identity-provider assurance, and recovery from a
compromised bootstrap operator are out of scope. Do not connect real systems or
use confidential data.

## Phase 9 follow-up

- Run the bounded benchmark against disposable SQLite and PostgreSQL instances
  under documented hardware/software conditions; compare throughput and
  latency without treating a local result as a service-level guarantee.
- Review findings with an independent security reviewer before expanding the
  deployment model.
- Validate installation steps on a clean Windows account and record friction
  from developer feedback before adding hosted registration or monitoring.

