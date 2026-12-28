# Local validation plan

Use disposable synthetic data and loopback services only. Acceptance criteria in order:

1. Inject failures during admission, persistence, policy recheck, approval consumption and execution. Roll back uncommitted work. After a lost response and restart, exact replay must recover the original record without another execution or charge. Reject changed intent. Reuse expiry, revocation, quota, perimeter and concurrency tests.
2. Run the same bounded mix on SQLite and PostgreSQL. Require one execution per key, one successful approval per hold, independent workspace caps, and measurable throttling. Report errors separately and never retry automatically.
3. Demonstrate enforcement, shadow replay, signed evidence verification and recovery with temporary data. Exclude identifying inputs from reports and exercise canaries. Reject incompatible active policies and saved cases.
4. Exercise a fake connector only after gateway checks. A timeout after effect stays uncertain until explicit reconciliation. A changed definition or payload cannot authorize a retry. Keep MCP local.
5. Rehearse backup and restore to a new database. Check paused state, revoked access, denied pending work, policy retention and failure handling. Never operate on a user's active database.

## Rehearse locally

From the checkout root with Python 3.12+ and requirements installed, run the following commands. No live credentials, browser, provider, Docker or listening API are needed for the lab.

```powershell
python -m scripts.trust_lab --preflight
python -m scripts.trust_lab
python -m unittest discover -s tests -v
```

The CLI prints JSON to stdout and exits nonzero on a failed check. To retain it, redirect stdout to a new private file. Preflight checks runtime, migration, database health and loopback request handling on temporary data. It does not check Windows account recovery, DPAPI, installed model access or deployment settings. The full lab explains why a draft would deny an update that the active policy holds. A failed expectation is an intentional demonstration. Only the active policy and the operator's decision govern execution.

The lab verifies an Ed25519 audit bundle against the temporary installation's fingerprint. The report itself is unsigned. This checks a round trip in one process. A local operator can change the source database before signing. The fake connector mirrors a completed synthetic request into an in-memory ledger. Its description cannot grant permission. The journal is lost on process exit. No live connector is registered.

## When a response is lost

Prepare the intent before the first submission. For restart recovery, store `handle.body` privately with the original installation, workspace and agent identifiers. Reload with `PreparedRequest(saved_body)`. The body carries exact parameters and a key but no token. Never log it. Use only trusted saved handles.

```python
from sdk.actvern_client import OutcomeUnknown, PreparedRequest

handle = client.prepare("customer.update", customer_id="demo-001", next_status="inactive")
# Save handle.body in your private checkpoint store here.
try:
    record = client.submit(handle)
except OutcomeUnknown as exc:
    record = client.reconcile(exc.handle)  # lookup only, no tool invocation
```

| Observation | Next action |
| --- | --- |
| executed or denied | Use the result or stop on denial. |
| pending | Wait for human review. Use client.resume(record["id"]) on the next wake-up. |
| None or lookup failed | Keep the checkpoint uncertain. Confirm the same installation, database and agent, then look up again. A missing row may reflect an in-flight request, wrong scope or restored backup. |
| 409 | Stop. Verify the original key and parameters. A changed operation needs its own approval and key. |
| 429 | Wait at least the supplied valid interval. The SDK helper retry_after(exc.response) and MCP retry_after_seconds accept 1–60 seconds. Missing or malformed values require manual scheduling. |
| 503 or other ambiguous failure | Inspect the record first. No automatic retry. |

POST /api/actions/lookup puts the original payload in the body to avoid logging keys in URLs. It authenticates the current agent, checks exact intent and consumes no action quota. An explicit same-handle submission can create an action if none is recorded. Only consider it when the original scope and database continuity are known and the action is still wanted. Never assume a restored database remembers later effects.

For the simulated connector, the timeout follows a write. The journal suppresses a second dispatch. Reconciliation reads the independent ledger by operation ID and confirms the expected value. An absent or conflicting receipt stays uncertain and needs operator investigation. A gateway record alone cannot establish a future external effect. There is no exactly-once guarantee.

## Workload protocol

```powershell
python -m scripts.benchmark_gateway --mixed sqlite --workers 2 --requests 24
# Set ACTVERN_TEST_POSTGRES_URL privately to a disposable loopback PostgreSQL database.
python -m scripts.benchmark_gateway --mixed postgres --workers 2 --requests 24
```

Use a literal loopback IP, no URL options, and a test user allowed to create schemas. The PostgreSQL experiment creates a random schema and removes only that schema on normal cleanup. SQLite uses a temporary file. Both build the schema from metadata. Run migration tests separately. Mixed mode ignores the live SDK token and URL.

Two workspaces each start with one scoped agent and a held update. Each of 2–4 independent processes submits the shared key in each workspace and races to approve each hold. Then 8–100 total unique intents alternate in pairs between time reads and denied deletes. The workspace cap is two plus floor(unique intents / 4). One fixed clock minute removes rollover variability. The test checks the same duplicate ID, a single execution and approval, quota accounting, denial and wait headers. A 200 can carry a policy denial. The 409 losers and deliberate 429s count toward aggregate throughput and nearest-sample latency percentiles.

These are short ASGI TestClient measurements, including synchronization and excluding process startup, setup, HTTP transport and model calls. Scheduling changes which tool hits the cap. SQLite serializes transactions with BEGIN IMMEDIATE and a 10-second busy timeout. PostgreSQL uses row locks, so a shared agent or workspace can still serialize work. Serialization failures and deadlocks surface as 503 with no automatic replay. Worker counts are bounded, CPU and memory are not isolated. No sustained saturation, network partitions or power-loss guarantees are measured.

## Upgrade and recovery drill

1. Stop the launcher. Preserve the original database, sidecars and bootstrap recovery material separately. Make a fresh backup using the README instructions.
2. Run `python -m scripts.trust_lab --snapshot <private-backup-file>` on a trusted current-revision SQLite backup. The command rehearses restore into temporary storage. Older revisions need an offline migration of a disposable copy first. Never retry a partial upgrade against the only copy.
3. Startup validates active rules and saved cases against the installed schemas before serving. Incompatibilities block startup or publication of a restored copy. Correct the affected policy or case with the previous compatible release using a preserved database. Historical policy versions remain historical. This does not detect semantic drift that still passes type validation.
4. Restore into a new file. Verify paused workspaces, disabled identity memberships, revoked credentials, retained policy, denied holds and recovery audit entries. Recover administrator access, review cases and outstanding operations, re-register agents and rebind identities deliberately. Resume only after review. The lab checks the synthetic recovery path, not disk failure or external reconciliation.

## Artifact privacy contract

| Surface | Fields and limits |
| --- | --- |
| Workspace and identity tables | Workspace ID, name, creation time. Administrator ID, workspace, token digest, expiry, active flag, membership ID. Membership ID, workspace, issuer, subject and active flag. Agent ID, workspace, name, grants, token digest, credential epoch, expiry and active flag. |
| Policy and runtime tables | Workspace, version, rules, update status, timestamps, history actor. Cases store workspace, request ID, grant flag and expectation. Runtime stores workspace, version, epoch, pause flag, action/chat caps, counters and window start. |
| Request and customer tables | Request, workspace and agent IDs, request key, credential/runtime epochs, action, customer ID, arguments, next status, status, decision, policy version, result, creation and approval expiry. Customers include workspace, ID, name and status. Scoped record responses omit request keys but include synthetic parameters and results. |
| Audit and trace | Sequence, workspace in storage, request ID, event, actor, timestamp and event details. Tool traces use action, decision, reason, outcome, policy version and duration as applicable. Administrative events include IDs, epochs, versions, settings, case expectations and recovery flags. No prompt, raw tool payload or credential is needed. |
| Errors | Validation location category and type, fixed gateway messages and optional Retry-After. MCP returns status, HTTP status and a fixed message, plus reason and optional wait for 429. These controls do not sanitize third-party logs or arbitrary debug tracebacks. |
| Exports | Visible JSON includes loaded audit fields. Signed evidence adds workspace, export time, format, filters, snapshot, pagination, limit, event count, key fingerprint, algorithm, public key and signature. Filters are operator supplied verbatim. Never put secrets in filters, names or URLs. |
| Backup | Full SQLite contents including request keys, arguments, results, identity data, hashes, audit and schema revision. Treat as private. The separate bootstrap file is excluded. No existing backup or audit log is purged by the lab. |
| Lab report | Software, schema, policy and case versions, OS, Python, SQLite, checks, fixed remedies, decision reasons, approval path and simulated reconciliation guidance. No raw identifiers, arguments, tokens or prompts. The optional real model adapter sends prompts and synthetic results to its provider outside this lab. |
