# Actvern

An experimental, self-hostable governance and testing platform for AI agents, aimed at individual developers and small teams.

**Development status:** local proof of concept, with workspace isolation, local-first policy management and optional model/identity integration. Do not deploy publicly or use real customer data, production credentials or live tools. This is not a production security guarantee.

## Phase 15 — Desktop preview

With Tk, the existing Python dependencies and the current dashboard build available, run `python -m scripts.desktop`. Pair your browser from the native window to work in a disposable local workspace. The [desktop guide](docs/DESKTOP.md) covers the developer ZIP, per-platform build jobs and current validation limits.

## Phase 14 — Actvern Local preview

With existing dependencies and a current React build, run `python -m scripts.local_app` from a private terminal. Open the printed loopback address, pair once, and use **Stop Actvern** or Ctrl+C to finish. The default workspace is temporary. The [local runtime guide](docs/LOCAL_APP.md) covers optional saved profiles, test evidence, limits and packaging choices. This source preview keeps files, external models and identity providers disabled.

## Phase 13 — Human operator walkthrough

Run `python -m scripts.operator_demo` with the dashboard built for a fresh scripted proposal and a real browser decision. Use `--interactive` for independently chosen SDK requests. The [walkthrough](docs/OPERATOR_DEMO.md) explains approval, rejection, scoped readback, interruption handling and cleanup. The launcher never resolves approvals itself.

## Phase 12 — Disposable file connector

The [file walkthrough](docs/FILE_DEMO.md) adds real, opt-in list, read and approved create operations inside a new temporary directory. Run `python -m scripts.file_demo` to exercise rejection, or `python -m scripts.file_demo --approve-create` to approve the fixed example and verify readback. Ordinary launches leave file tools disabled. Use only synthetic disposable data. Private request records and backups can contain file contents.

## End-to-end demo

For an offline walkthrough with disposable data, install the Python requirements
and run `python -m scripts.trust_lab` from the checkout root. It reports policy
decisions, approval, simulated timeout reconciliation, evidence verification
and a paused recovery drill. See the [local validation guide](docs/LOCAL_VALIDATION.md)
for the Phase 11 SDK, mixed workloads, preflight checks and privacy inventory.

1. The bootstrap administrator creates an isolated demo workspace; Actvern issues a workspace administrator credential once.
2. A workspace administrator registers an agent with limited grants and a time-to-live.
3. The agent requests a synthetic customer operation:
   - `customer.read`: allowed if granted, then executed and audited.
   - `customer.update`: waits for administrator approval (five-minute expiry).
   - `customer.delete`: denied; no destructive tool implementation exists.
4. The administrator approves or rejects the exact immutable pending action. The server rechecks the agent's credential, policy and approval expiry before executing.
5. Each workspace has its own mock record, requests and audit history. The bootstrap token cannot read workspace data; a workspace administrator cannot see or approve another workspace's operations.

The Phase 3 dashboard creates a workspace, then lets you register an agent in the Agent registry. The legacy demo is still available at /demo. Tokens are held in memory in the tab; closing it loses that demo session. Workspace administrator tokens expire after 24 hours, and agent credentials expire after one hour by default. There is no account recovery/renewal mechanism yet.

## Actvern Local on Windows — recommended quickstart

Install Python 3.12+ and Node.js 22.12+ first, clone/download the repository, and open PowerShell inside it. Run:

```powershell
.\Start-Actvern.ps1
```

The launcher creates a virtual environment, installs dependencies, builds the React dashboard, migrates the local SQLite database, and starts Actvern at `http://127.0.0.1:8000`. It stores persistent data and a randomly generated bootstrap credential under `%LOCALAPPDATA%\Actvern`. The bootstrap credential is encrypted using Windows DPAPI for your current user. Retrieve it explicitly with `.\Get-ActvernCredential.ps1` (from the checkout) or start with `-ShowBootstrap`; paste it into the dashboard only when needed. Do not share or commit the credential. Ctrl+C stops the local server.

The launcher makes an integrity-checked local SQLite backup before a detected schema-version change; backups stay under the local data directory and never include the bootstrap credential file. A manual backup is available with `python scripts/backup_local.py --source <database> --destination <new-backup-file>`. No existing backup is overwritten. Preserve your bootstrap credential separately.

The launcher accepts `-Port 8001`, `-NoBrowser`, `-PrepareOnly` and an explicit `-DataDir`. It never changes system-wide PowerShell execution policy, never binds to all network interfaces, and never uses a preconfigured remote database. If your PowerShell policy restricts scripts, inspect the script and use the manual commands below instead.

Actvern Local runs independently; the future public registration/optional remote monitoring service is not implemented. There is no automatic cloud registration or monitoring.

## Quickstart — SQLite development demo

Python 3.12+, from the project directory:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export ACP_ADMIN_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
printf 'Bootstrap token: %s\n' "$ACP_ADMIN_TOKEN"
uvicorn app.main:from_environment --factory --host 127.0.0.1 --port 8000
```

On Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:ACP_ADMIN_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:ACP_ADMIN_TOKEN
uvicorn app.main:from_environment --factory --host 127.0.0.1 --port 8000
```

Build the React dashboard first using the commands in the next section. Open http://127.0.0.1:8000 and paste the generated token. Test the three operations, resolve the pending update, and inspect the audit trail. The API reference is available at /docs.

The default database is `data/demo-v4.sqlite3` and is created locally. Older local demo databases are not modified automatically. Use the new default for a clean v3 demo, or migrate a disposable database deliberately with Alembic.

## React dashboard

Install Node 22 or later and build the frontend:

```bash
cd frontend
npm ci
npm run build
cd ..
```

The FastAPI app serves the compiled dashboard at /. If the frontend is not built, the legacy console is served instead. For frontend development, run `npm run dev` in frontend while the API runs on port 8000. The Vite proxy connects to the local API. Never publish the local prototype directly to the internet.

The dashboard includes workspace overview, agent registration, credential rotation and revocation, approval inbox, audit export, local workspace recovery, versioned Policy Studio with non-executing replay, direct tools and a chat playground. Direct tools work without a model key.

## PostgreSQL development environment

With Docker Compose available, start a disposable loopback-only database:

```bash
docker compose up -d --wait db
export ACP_DATABASE_URL="postgresql+psycopg://actvern:actvern-local-only@127.0.0.1:5432/actvern"
# Set ACP_ADMIN_TOKEN as above.
alembic upgrade head
uvicorn app.main:from_environment --factory --host 127.0.0.1 --port 8000
```

For PowerShell, set `$env:ACP_DATABASE_URL` instead of export. The password in Compose is a development-only example; never reuse it outside your local machine.

The PostgreSQL server requires the explicit versioned migration before booting. Start with a new empty database; the versioned schema is not a production upgrade from any Phase 1 database. Never run a downgrade against valuable data.

## Policy Studio and local recovery

A workspace administrator can preview a candidate policy against up to 100 recent requests with the agents' **current** grants and credential state; the preview never invokes tools. Publishing creates a versioned policy with optimistic version checking and an audit event. Overrides only tighten the built-in policy; destructive tools stay denied and customer updates cannot bypass human approval. Held requests are rechecked against the current policy version and credential epoch at resolution, so an old authorization cannot silently survive a rotated credential or policy update.

The local bootstrap credential can list saved workspace metadata and recover a chosen workspace's administrator access. Recovery revokes prior local administrator sessions while retaining the workspace, agents, requests, and audit records. OIDC memberships and their sessions are managed independently. This is a deliberate local-root capability, so keep the saved token file private and backed up appropriately.

An agent can query only its own request status. The optional Python SDK (in `sdk/actvern_client.py`) accepts a scoped agent token and a loopback origin. It is framework neutral and never automatically retries side effects:

```python
import os
from sdk.actvern_client import ActvernClient

with ActvernClient(os.environ["ACTVERN_AGENT_TOKEN"]) as client:
    result = client.request("system.time", request_key="example-time-001")
    print(result["status"], result["result"])
    print(client.status(result["id"]))
```

When retrying an uncertain request, retain its original idempotency key rather than generating a new one.

## Optional real model integration

Actvern includes a guarded OpenAI Chat Completions adapter. Configure a compatible tool-calling model and your own API key as server-side environment variables:

```bash
export ACTVERN_MODEL_NAME="<your accessible tool-calling model>"
export ACTVERN_MODEL_API_KEY="<your own key>"
```

Do not paste keys into a browser field, prompt, GitHub or chat. Actual provider calls incur costs. The default is disabled. Restart the API; the playground's chat control becomes available. The model sees your submitted prompt and synthetic tool results; do not submit personal or confidential information.

The adapter accepts only five typed tool requests: read/update/delete the synthetic customer, read real UTC time, and bounded arithmetic. Every valid call goes through the same Actvern gateway. A customer update still waits for human approval, and deletion remains denied. No real service credentials or unbounded external actions are supported. Model calls are tested using a mocked provider contract; a live provider request requires your valid credentials and was not verified in CI.

## Optional OIDC identity foundation

Configure a trusted identity provider/application with:

- `ACTVERN_OIDC_ISSUER`: exact HTTPS issuer
- `ACTVERN_OIDC_AUDIENCE`: API audience
- `ACTVERN_OIDC_JWKS_URL`: trusted issuer's HTTPS JWKS endpoint
- `ACTVERN_OIDC_CLIENT_ID`: browser public client ID (authorization code with PKCE)
- `ACTVERN_OIDC_SCOPE`: API scope (default `actvern:admin`)

Configure the provider to issue RS256-signed JWT **access tokens** with the API audience, subject, expiration and required scope; allow the exact local redirect URI `http://127.0.0.1:8000/oidc/callback` and appropriate browser-origin access. Provider-specific audience/resource settings vary; this foundation is not a universal SSO integration.

A bootstrap operator explicitly binds the provider's stable subject (not an email address) to a workspace using the management UI or API. The user enters that workspace ID and signs in with the provider. Actvern validates the signed token, issuer, audience, expiry, scope and active membership before issuing a short-lived workspace admin credential. Revoking the binding revokes its existing sessions.

The UI uses OIDC authorization code + PKCE and removes the provider session data after exchanging the token. JWT signature, scope, audience, expiry, workspace binding and revocation are automated-test covered. An external identity provider must be configured and tested before live use; enterprise readiness is not claimed.

## Tests

```bash
python -m unittest discover -s tests -v
```

The GitHub workflow runs the same suites using SQLite and PostgreSQL, migration drift checks, both browser smoke tests, and a Windows-local launcher/persistence test. PostgreSQL tests use isolated temporary schemas on an explicitly provisioned test database. Browser tests use a fresh SQLite file and synthetic credentials.

## Architecture

```
Bootstrap -> workspace -> scoped admin credential
                   |
Agent credential -> authenticated gateway -> deterministic policy
                                         |-> deny + audit
                                         |-> pending, expiring approval -> scoped admin
                                         |-> mock action + audit
```

- FastAPI, SQLAlchemy Core, PostgreSQL, Alembic.
- SQLite remains a portable local test adapter.
- React/TypeScript management dashboard with a retained compatibility demo at /demo.
- Composite foreign keys enforce workspace-owned agents and customers at the database layer. Queries are scoped to the authenticated workspace; PostgreSQL row-level security is not yet enabled.
- PostgreSQL row locks and transactions protect concurrent decisions and repeated request keys. SQLite serializes write transactions in the demo.

See [roadmap](docs/ROADMAP.md) and [security boundaries](docs/SECURITY.md).

## License

License selection is pending project-owner confirmation. Do not assume commercial or redistribution permission until a license is added.

### Phase 5: local reliability and recovery

Actvern now checks the database on `GET /health` (503 when unavailable),
rejects untrusted Host headers and cross-origin browser requests, caps incoming
request bodies at 64 KiB including chunked uploads, and avoids echoing submitted
values in validation errors. The environment entry point accepts loopback hosts
only; it is not a reverse-proxy or Internet-facing deployment configuration.
Model traffic is limited to two concurrent chat turns per server process, with
a retryable busy response; malformed or duplicate provider tool-call envelopes
are rejected before any tool runs. A failed turn after tool execution may still
have recorded effects; inspect the audit trail rather than blindly retrying.
The launcher holds an exclusive per-data-directory lock and opens the browser
only when the health endpoint responds.

To make a verified SQLite backup and recover it into a **new** file (stop the
local app first and run from the repository root in PowerShell):

```powershell
.\.venv\Scripts\python.exe -m scripts.backup_local --source "$env:LOCALAPPDATA\Actvern\actvern.sqlite3" --destination "$env:LOCALAPPDATA\Actvern\backups\manual.sqlite3"
.\.venv\Scripts\python.exe -m scripts.restore_local --source "$env:LOCALAPPDATA\Actvern\backups\manual.sqlite3" --destination "$env:LOCALAPPDATA\Actvern\recovered.sqlite3"
```

Recovery checks SQLite integrity, foreign keys and the current schema revision;
it will never replace the active database or an existing recovery copy. Keep
the original database and bootstrap token in a private directory. To activate
a recovery copy, stop Actvern, retain the original database and any WAL/SHM
sidecars in a separate private directory, and explicitly place the recovered
file at the configured database path. Restoring a snapshot rolls back later records. The recovery copy revokes all
agent and administrator credentials, disables OIDC memberships, denies pending
requests and records recovery in each workspace audit. Recover local administrator
access and explicitly re-register agents or rebind identities as needed. These
controls improve defense in depth but are not a security audit or multi-tenant
production deployment guarantee.

### Phase 6: runtime containment and usage budgets

The Overview dashboard includes workspace-wide request budgets and an emergency
pause. Budgets are durable fixed-minute counters, shared across all agents in
one workspace and across server processes using the same database. Defaults:
120 newly admitted tool requests and 10 model turns per minute. Configure limits
from 1–1000 and 1–120 respectively; the API rejects excess requests with 429 and
a Retry-After header. A matching idempotent action replay returns the original
record without consuming another slot. A pending/denied new tool request does
consume a slot. A model turn may entail two provider calls and up to five
individually governed tools; these limits are **not** token or monetary budgets.

Emergency pause blocks new tool requests and model turns (423), permits existing
record inspection, and changes the runtime epoch. Old pending approvals and
in-flight model-generated tools cannot execute after a pause/resume cycle.
Already completed tools cannot be undone, and in-flight network requests cannot
be recalled. Administrators can inspect audit records and explicitly resume;
settings updates use version checks and are audited. Restored snapshots begin
paused, with all old credentials revoked. The Windows launcher backs up and
upgrades the database to revision 0004 automatically; older snapshots must be
migrated offline with their matching schema before recovery into this release.

Design references: [OWASP agentic tool misuse](https://genai.owasp.org/agentic-applications-2026/asi02-tool-misuse-and-exploitation/),
[OWASP unbounded consumption](https://genai.owasp.org/llmrisk/llm102025-unbounded-consumption/),
and [NIST AI RMF Core](https://airc.nist.gov/airmf-resources/airmf/5-sec-core/).
These informed the design; they do not certify Actvern's security or compliance.

### Phase 7: permission-aware tool discovery and local MCP integration

Actvern's agent-scoped `GET /api/agent/tools` lists built-in executable tools
that the current credential and workspace policy permit, including whether
human approval is required. Paused workspaces advertise no executable tools.
The backend enforces the current policy, expiry, quota and pause state on each
request independently of discovery. Deletion is never advertised. The Python
SDK supports `client.tools()`.

Connect an MCP-compatible client using the official Python SDK's stdio transport
(no additional listening port and no arbitrary shell/HTTP actions). Install
optional dependencies from the cloned Actvern folder:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp.txt
```

Create a scoped agent in the dashboard, copy its token privately, and configure
your MCP client's subprocess command and environment. Example portable client
configuration (replace the path and configure the token privately in your
client's secret/environment settings; do not commit real tokens):

```json
{
  "mcpServers": {
    "actvern": {
      "command": "C:/path/to/Actvern/.venv/Scripts/python.exe",
      "args": ["-m", "sdk.mcp_bridge"],
      "cwd": "C:/path/to/Actvern",
      "env": {
        "ACTVERN_LOCAL_URL": "http://127.0.0.1:8000",
        "ACTVERN_AGENT_TOKEN": "<scoped-token>"
      }
    }
  }
}
```

Client configuration formats vary. The MCP process must run with the checkout
on its Python import path. Use only trusted clients and private token storage;
do not expose the bootstrap or administrator token to MCP. Use
`customer_update` with a stable `request_key` and `next_status`; the result
returns a pending request ID for dashboard approval, not an executed update.
Use `action_status` to inspect that request after approval. The bridge
re-discovers access before each invocation and never retries a side effect.
This is an MCP integration for Actvern's fixed, synthetic/bounded tools, not a
general-purpose third-party MCP proxy.

The Audit dashboard now supports exact server-side filters by event type,
request ID and actor ID. Cursor pagination fixes a sequence cutoff; newer sequence numbers do not shift
older results. It is not a long-lived database transaction snapshot: concurrent
late commits with lower sequence numbers may require a fresh search. Export visible JSON exports exactly
the loaded rows, not the whole database. All queries remain workspace-scoped.

References: [MCP tools specification](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
and [official Python SDK](https://github.com/modelcontextprotocol/python-sdk).

#### Optional live provider verification

After configuring your own model API key and model on the local backend, create
a dedicated agent granted **only** `system.time`, set its token in
`ACTVERN_AGENT_TOKEN`, and deliberately invoke a live model turn:

```powershell
.\.venv\Scripts\python.exe -m scripts.verify_model --confirm-live-model
```

This checks that the model requested the permitted tool, that Actvern actually
executed it, and that the request is retrievable through the agent-scoped API.
It may incur provider charges; it never automatically retries. The automated
suite uses synthetic credentials and mock provider responses, not a paid live
model or real external OIDC service. Configure an actual identity provider
using the existing README identity instructions to verify real sign-in.


### Phase 8: protected local bootstrap and signed audit evidence

The Windows launcher stores its bootstrap token in `bootstrap.dpapi` using
Windows PowerShell SecureString's current-user DPAPI protection. It no longer
prints the credential on normal startup or leaves its plaintext file on disk.
Existing `bootstrap.token` files are migrated without rotating the token:
encrypt to a new file, decrypt and verify it, then remove the matching legacy
plaintext file. A corrupt or conflicting credential stops startup without
overwriting saved files. An existing database with no credential also stops
rather than silently creating a new root. The launcher restores its previous
credential environment variable when it exits.

To reveal your credential intentionally in a separate private PowerShell:

```powershell
.\Get-ActvernCredential.ps1
# For a non-default data directory, pass the same -DataDir used at launch.
```

DPAPI protects data at rest against other Windows accounts; processes running
as your unlocked Windows user may still decrypt it, and the backend holds the
credential in memory. File deletion is not secure erasure of old disk copies.
Keep a private recovery copy of the bootstrap credential separately (for
example in your password manager), not in GitHub, an audit export, or logs.
The encrypted token file is tied to the Windows account and may be unusable
on a different machine or after account recovery.

The Audit page now provides **Export signed evidence**. Actvern signs up to
500 matching workspace events and a manifest (workspace ID, filters, sequence
cutoff, export time, count, continuation cursor) using Ed25519. The stable
installation signing key is domain-separated from the bootstrap credential.
The signature is over Actvern v1 canonical JSON (UTF-8, sorted keys, compact
separators, finite numbers); the public key fingerprint is SHA-256. Audit
exports do not expose the private key or bootstrap credential. Before sharing
a bundle, record the signing fingerprint independently from **Show signing
fingerprint** on your trusted dashboard. Verify offline:

```powershell
.\.venv\Scripts\python.exe -m scripts.verify_evidence .\actvern-audit-evidence.json --expected-fingerprint <trusted-64-hex-fingerprint>
```

The verifier rejects modifications and different signing identities. A partial
bundle contains a continuation cursor; it is not the complete audit history.
This authenticates the exported evidence and detects changes after export;
it does not prove that the database was never modified before signing, certify
timestamps, or make the local root trusted by an external authority. An operator
with the bootstrap secret can sign new evidence. Rotating/replacing the
bootstrap secret changes the signing identity; keep the previously trusted
public fingerprint with older evidence.

Design references: [Microsoft DPAPI](https://learn.microsoft.com/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)
and [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html).

### Phase 9: validation and packaging

The initial threat model is in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).
It records the local trust boundaries, assets, and remaining exposures; it is
not an independent review. A bounded benchmark measures the local gateway
using only the harmless `system.time` tool. It creates audit rows, so use a
disposable workspace and a dedicated agent granted only `system.time`:

```powershell
$env:ACTVERN_AGENT_TOKEN = "<dedicated-system-time-agent-token>"
.\.venv\Scripts\python.exe -m scripts.benchmark_gateway --requests 60 --workers 4
```

The benchmark refuses agents with broader grants, limits each run to 100
unique requests, and never retries. Results depend on the local machine and
database and do not establish production capacity. Clean-install validation
and workload results against disposable SQLite and PostgreSQL databases remain
to be recorded.

### Phase 10 — Policy regression checks and request traces

Back up existing databases before upgrading. The Windows launcher migrates
automatically. For an Alembic-managed database, set ACP_DATABASE_URL to that
database and run `alembic upgrade head` (revision `0005_policy_cases`).
For an unversioned development database, start with a fresh file and retain
the original separately. Rebuild the dashboard after upgrading.

1. In Policies, choose the allowed customer update status. With either status
   enabled, the original approval requirement still applies. The API accepts
   `update_status` as `active` or `inactive`. Omitting it preserves the
   current restriction. Explicit JSON null clears it.
2. Preview the draft. Each recent request shows the recorded decision and
   explains both the current and proposed decision. Save a candidate as the
   expected result only after reviewing it. Up to 100 saved cases per workspace
   retain a reference to the immutable request and freeze whether the agent
   had an active grant at save time. They survive changes to recent history.
   Preview runs no tools. The dashboard requires preview before publication.
   Failures are advisory and the API still supports direct versioned publishing.
3. For a changed action, reject the original and submit a new request with a
   fresh key. In an agent workflow, checkpoint the pending request ID. Call
   `client.resume(request_id)` once per wake-up. A return value of `None`
   means stay paused. Only continue with a result when the returned status is
   `executed`. Handle `denied` as terminal. An expired hold may remain pending
   until resolved. The caller owns checkpoint persistence and scheduling.
4. In Audit, choose Trace to filter by request ID. New policy, approval and
   execution events carry an outcome, policy version and per-step elapsed
   milliseconds. Timing excludes human wait and network time. These local
   events omit prompts, credentials, arguments and results. The separate
   request record retains synthetic parameters for review. Requests rejected
   before admission have no trace. No external telemetry is sent.

Run the deterministic offline scenarios with
`python -m unittest discover -s tests -p test_policy_scenarios.py -v`.
The scripted model exercises gateway enforcement without measuring a real
model's susceptibility to malicious instructions.
