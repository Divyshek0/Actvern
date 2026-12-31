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

## M2a filesystem claim boundary

Every file list, read and approved create consumes authorization in a short
transaction. A direct read or list uses the admission transaction. A held
operation rechecks the administrator, membership, agent, grants, policy,
runtime and credential epochs, deadline and exact provision binding while
locked. Only the original caller that observed a successful claim commit
can enter the handler. There is no separate dispatch gate or background
worker. A pause or revocation committed before the claim blocks it.
**A pause cannot cancel an already claimed operation**, even if OS I/O has
not started. Later changes cannot suppress recording a result.

The claim and `tool.claimed` event commit together. Direct and approval-held
list/read now emit this event before their ordinary result event. Create
keeps its existing claim event. No database transaction spans filesystem
I/O. Result and audit commit together against the outstanding claim and
original intent. Synthetic customer operations, time and arithmetic retain
their single transaction.

While a handler runs, a scoped duplicate, SDK lookup or MCP status check
returns the same ID, `outcome_unknown` and no result. The dashboard keeps the
request in review. This state proves neither a crash nor an effect. If the
claim acknowledgement is lost, the caller stops without invoking. A crash
or failed result commit can leave the same state after a partial or complete
write. A lost result acknowledgement may instead leave a committed result.
Inspect the original record. Never replay, take over an old claim, or infer
success from matching bytes. Repeated approvals conflict. There is no
automatic recovery or manual outcome override.
The disposable directory remains outside the database and is not an OS
sandbox. Restore cannot reconstruct missing effects.

## M2b recovery evidence

An in-memory entry covers claim commit, filesystem I/O and finalization.
Cleanup runs on exceptions, including lost acknowledgements. A crash loses
the entry. Correlation uses a random worker incarnation and an attempt ID
in the existing audit events. Neither identifier authorizes execution.
Only a matching local entry supports an in-flight observation. A matching
committed uncertain result records that the handler returned or raised.
Legacy records, other workers and lost result commits can leave activity
unconfirmed. Wall-clock age, process IDs, a missing lock or an empty
local set never authorize takeover. The display is a point-in-time sample.

The administrator endpoints lock the scoped request and read its complete
event history. A structured observation must match the latest sequence.
The server supplies actor, time and attempt metadata. No free text, file
contents, credentials or per-request keys are accepted as evidence. A peer
can append an inconclusive review while the owner is running. A subsequent
real result still commits. Retirement is a human attestation, never a
gateway determination of worker death, file creation or non-creation.
Audit integrity still depends on the local database and administrator.

The [offline drain procedure](FILE_DEMO.md#offline-drain-and-review)
requires control of every participating worker and restart mechanism.
Multiple PostgreSQL clients can report different local counts. Actvern
cannot prove global quiescence, terminate processes or detect a hidden
peer. Leave the outcome unknown whenever evidence is insufficient.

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

