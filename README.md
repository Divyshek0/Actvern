# Actvern

**A local gateway for deciding what an AI agent can do.** Give an agent a limited set of tools, review sensitive actions before they run, and trace each decision back to the request that caused it.

[Quickstart](#quickstart) · [Screenshots](#screenshots) · [Architecture](#architecture) · [Approval workflow](#approval-workflow) · [SDK](#python-sdk) · [Data model](#data-model) · [Verification](#verification)

![Actvern workspace with two agents, one pending approval, three executed actions and one denial](docs/images/workspace.png)

**Phase 16 · Approval and recovery workflows** · Python 3.12+ · FastAPI · React + TypeScript · SQLite · PostgreSQL development support

> Use synthetic data on a trusted machine. The desktop preview listens on IPv4 loopback and discards its workspace on normal shutdown. It runs with your OS account's permissions. Keep it private. See the [security boundaries](docs/SECURITY.md) and [threat model](docs/THREAT_MODEL.md).

## Quickstart

Start from the repository root with Python 3.12+ and Node.js 22.12+. The desktop window also needs Tk. No model API key, Docker container or external account is needed for this walkthrough.

**1. Create a Python environment.** Choose the commands for your shell.

Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Linux or macOS shell

```bash
python3 -m venv .venv
source .venv/bin/activate
```

**2. Build the dashboard and launch.** On Windows, use `npm.cmd` if your shell restricts PowerShell scripts.

```sh
python -m pip install -r requirements.txt
npm ci --prefix frontend
npm run build --prefix frontend
python -m scripts.desktop
```

**3. Pair your browser.** Copy the address from the window, open it in a trusted browser and verify the port. Select **Show code** and enter the single-use code within two minutes. If Tk is unavailable, launch with `python -m scripts.local_app` in a private terminal instead.

**4. Try a decision.** In **Agents**, keep `customer.read` and add `customer.update`. Register the agent. In **Playground**, request an update of `demo-001` to `inactive`. Open **Approvals**, inspect the exact parameters and choose a decision. Check **Audit**, then run `customer.read` in Playground.

| Operator decision on a fresh record | Request status | Audit events after the decision | Readback |
| --- | --- | --- | --- |
| Reject | `denied` | `approval.denied` | `active` |
| Approve while still authorized | `executed` | `approval.granted` → `tool.executed` | `inactive` |

**5. Stop Actvern** from the dashboard or launcher. Closing the browser alone leaves the gateway running. Export any evidence you want to retain before stopping.

### Choose a workflow

| Goal | Entry point | What to expect |
| --- | --- | --- |
| Try the desktop preview | [Desktop launcher](docs/DESKTOP.md) | Tk pairing and shutdown controls, browser dashboard and temporary SQLite |
| Keep a local workspace | [Terminal launcher](docs/LOCAL_APP.md) | Explicit `--init` and `--resume` with an existing dedicated secret |
| Review a real file creation | [Operator walkthrough](docs/OPERATOR_DEMO.md) | Separate disposable file provision, human decision and gateway readback |
| Run offline checks | [Trust lab](docs/LOCAL_VALIDATION.md) | Scripted policy replay, timeout reconciliation, signature verification and restore drill |
| Develop integrations | [Development guide](docs/DEVELOPMENT.md) | Windows DPAPI launcher, SQLite or PostgreSQL API, optional model and OIDC configuration, local stdio MCP |

## Screenshots

These captures show the Phase 15 interface with fresh synthetic fixtures. Automated tests simulated the operator clicks. Select any screenshot to inspect the full image.

| Approval inbox | Audit trail |
| --- | --- |
| [![Exact customer update, reason, deadline and decision buttons](docs/images/approvals.png)](docs/images/approvals.png) | [![Workspace audit filters, event history and evidence export controls](docs/images/audit.png)](docs/images/audit.png) |
| Review what will change and when the request expires. | Follow the request ID from policy evaluation to the final result. |

### From a file proposal to a verified result

Run `python -m scripts.operator_demo` after building the dashboard. A scripted agent lists and reads temporary inventory files through the SDK. It calculates shortages and proposes one create-only `restock.txt`. **You decide** whether to create the file. For independently chosen requests, see [interactive mode](docs/OPERATOR_DEMO.md#interactive-agent).

| Before approval | After approval |
| --- | --- |
| [![Pending restock.txt with exact contents and source inventory](docs/images/operator-pending.png)](docs/images/operator-pending.png) | [![Created restock.txt with matching gateway readback and audit events](docs/images/operator-created.png)](docs/images/operator-created.png) |

In this run, the shelf held 10 clips against a target of 18. The proposal requested 8 clips, 7 notebooks and 1 pencil. The second view shows a separate read after committed success. Rejection leaves the file absent. **End demo** stops the service and cleans up the fixture.

<details>
<summary><strong>Policy Studio screenshot</strong> · Compare active and proposed decisions</summary>

![Policy Studio preview with a saved passing case and a proposed denial for math.calculate](docs/images/policy.png)

This draft tightens `math.calculate` from allow to deny. Preview compares recent requests and saved cases without running tools or changing the active policy. Review failures before publishing. Saved expectations are advisory.

</details>

## Architecture

```mermaid
flowchart LR
    Agent["Agent or script"] --> SDK["Python SDK"]
    Client["MCP client"] --> Bridge["Local stdio bridge"]
    Bridge --> SDK
    SDK --> Gateway
    Operator["Operator"] --> UI["React dashboard"]
    Launcher["Tk or terminal"] -->|Pair once| UI
    UI -->|Review and manage| Gateway["FastAPI gateway"]
    Gateway --> Rules["Grants, runtime limits and policy"]
    Rules -->|Hold| Inbox["Pending request"]
    Inbox -->|Review| UI
    Rules -->|Allow| Tools["Bounded tools"]
    Rules -->|Deny| Record["Request and audit records"]
    Tools --> Record
    Inbox --> Record
    Record --> DB[("SQLite or development PostgreSQL")]
```

The desktop and terminal launchers serve React and the API on one ephemeral loopback port. The gateway authenticates scoped credentials and enforces the current rules on every new action. A tool description, file content or model response cannot grant access.

| Tool | Built-in decision with an active grant | Scope |
| --- | --- | --- |
| `customer.read` | Allow | Synthetic customer |
| `customer.update` | Require approval | Synthetic status change, optionally restricted to one target status |
| `customer.delete` | Deny | No destructive implementation |
| `system.time`, `math.calculate` | Allow | UTC clock and bounded arithmetic |
| `file.list`, `file.read` | Allow when enabled | [Separate disposable connector](docs/FILE_DEMO.md) only |
| `file.create` | Require approval when enabled | Create a new file once, without overwrite or delete |

Workspace policies can only tighten the [built-in rules](app/policy.py). Missing grants deny access. **Emergency pause** blocks new work and invalidates existing holds even after resume. Fixed-minute workspace budgets return HTTP 429 with `Retry-After` when exhausted.

## Approval workflow

```mermaid
sequenceDiagram
    participant A as Agent
    participant G as Gateway
    participant O as Operator
    participant T as Tool
    A->>G: Submit action, exact parameters and request key
    G->>G: Check identity, intent, grants, budget and policy
    G-->>A: Pending request ID and expiry
    O->>G: Review the immutable request and submit a decision
    G->>G: Recheck policy, credentials, runtime and expiry
    alt Reject or fail authorization recheck
        G-->>O: Denied and audited
    else Approve within five minutes
        G->>T: Dispatch approved action
        T-->>G: Result or interruption
        G-->>O: Record outcome and audit events
    end
    A->>G: Read original request status
    G-->>A: Return the recorded state
```

An edit requires rejecting the original and submitting a fresh request. Reusing a key with changed intent returns a conflict. A hold can still appear pending after expiry, but it can no longer authorize execution.

### Recovery after a timeout

In **Playground**, choose **Check original request** after a lost direct-tool response. Actvern looks up the original key and parameters even if you have changed the form. Keep the tab open. **Forget lookup** discards the in-memory checkpoint and cannot cancel a request. See [browser recovery](docs/LOCAL_APP.md#browser-recovery).

```mermaid
flowchart TD
    Timeout["Lost response"] --> Lookup["Look up the original prepared request"]
    Lookup --> State{"Recorded state"}
    State -->|pending| Wait["Keep the workflow paused"]
    State -->|executed| Result["Inspect the recorded result"]
    State -->|denied| Stop["Stop without executing"]
    State -->|outcome_unknown| Review["Preserve evidence for operator review"]
    State -->|No record visible| Check["Check the original installation, agent and key"]
```

An interrupted file create may have taken effect. A matching file alone cannot prove which operation created it. Never automatically resubmit an uncertain write. Read the [recovery procedure](docs/LOCAL_VALIDATION.md#when-a-response-is-lost) and [file-specific limits](docs/FILE_DEMO.md).

## Python SDK

Use the paired server's origin without the `/local` path and a scoped agent token with `customer.update`. Supply both privately through the environment. Keep the original handle in a trusted checkpoint store if recovery must survive process exit.

```python
import os
from sdk.actvern_client import ActvernClient, OutcomeUnknown

with ActvernClient(os.environ["ACTVERN_AGENT_TOKEN"],
                   os.environ["ACTVERN_LOCAL_URL"]) as client:
    handle = client.prepare("customer.update",
                            customer_id="demo-001", next_status="inactive")
    try:
        record = client.submit(handle)
    except OutcomeUnknown:
        record = client.reconcile(handle)  # Lookup only. No resubmission.

    if record is None:
        print("No matching record visible. Stop and investigate.")
    else:
        print(record["id"], record["status"])
```

Use `client.status(request_id)` to inspect a known request or `client.resume(request_id)` once per workflow wake-up. Continue only after checking the result of an executed request. The [MCP bridge](sdk/mcp_bridge.py) uses local stdio and a scoped token. It adds no remote listener.

## Data model

The diagram shows the logical relationships in [the SQLAlchemy schema](app/store.py). Workspace-scoped foreign keys bind requests to their agents and any referenced customer. The combination of workspace, agent and request key is unique.

```mermaid
erDiagram
    WORKSPACES ||--|| RUNTIME_CONTROLS : limits
    WORKSPACES ||--|| WORKSPACE_POLICIES : enforces
    WORKSPACES ||--o{ POLICY_HISTORY : versions
    WORKSPACES ||--o{ AGENTS : registers
    WORKSPACES ||--o{ CUSTOMERS : owns
    WORKSPACES ||--o{ ADMINISTRATORS : authorizes
    WORKSPACES ||--o{ OIDC_MEMBERSHIPS : binds
    OIDC_MEMBERSHIPS o|--o{ ADMINISTRATORS : authenticates
    AGENTS ||--o{ REQUESTS : submits
    CUSTOMERS o|--o{ REQUESTS : targets
    REQUESTS ||--o| POLICY_CASES : anchors
    WORKSPACES ||--o{ AUDIT_EVENTS : records
    REQUESTS o|--o{ AUDIT_EVENTS : traces
```

**Privacy.** Audit traces omit prompts, credentials, tool arguments and results. Private request rows and backups can contain parameters, results and file contents. An Ed25519 signature authenticates exported evidence against a trusted fingerprint. It cannot establish the integrity of the database before signing.

## Verification

| Phase 15 validation | Result |
| --- | --- |
| Local Windows 11, Python 3.14, Tk 8.6 | 95 unit tests passed. Source, extracted ZIP and console-free Python launch verified. |
| Windows AMD64 and Linux x86-64 | CI built and smoke-tested the relocated developer ZIP and native folder on each platform. |
| SQLite, PostgreSQL, React, browser and Windows launcher | All five existing jobs passed. |
| macOS 15 | CI configured. The Phase 15 job was cancelled before validation. |

[Phase 15 CI run](https://github.com/Divyshek0/Actvern/actions/runs/52347247899) · [Current workflow](.github/workflows/test.yml) · [Build and test instructions](docs/DESKTOP.md)

With the environment active, install the optional MCP requirements for the full suite. The trust lab works with the base requirements alone.

```sh
python -m pip install -r requirements-mcp.txt
python -m unittest discover -s tests -v
python -m scripts.trust_lab --preflight
python -m scripts.trust_lab
```

The [trust lab report](docs/reports/phase-11/trust-lab.json) and bounded [SQLite](docs/reports/phase-11/sqlite-mixed.json) and [PostgreSQL](docs/reports/phase-11/postgres-mixed.json) runs use synthetic workloads. They do not establish production capacity or exactly-once external execution.

## Project status

| Milestones | Delivered |
| --- | --- |
| 1–4 | Gateway, workspace isolation, grants, expiring approvals, React console, optional model and identity integrations |
| 5–8 | Backup and paused restore, runtime controls, local MCP, Windows credential protection and signed exports |
| 9–11 | Threat model, benchmarks, policy regression cases, decision explanations, request traces and failure drills |
| 12–13 | Disposable file connector and an operator walkthrough with independent readback |
| 14–15 | Paired local runtime, desktop window, developer ZIP and multi-platform packaging pipeline |
| 16 | Paged approval inbox, request-specific audit links and recovery after interrupted browser requests |

**Still open.** macOS verification, clean-machine installer testing, signing, distribution and stronger OS isolation. The desktop preview leaves remote providers, identity integration and file tools disabled. See the [roadmap](docs/ROADMAP.md) and [development guide](docs/DEVELOPMENT.md).

## License

License selection is pending project-owner confirmation. Do not assume commercial or redistribution permission until a license is added.
