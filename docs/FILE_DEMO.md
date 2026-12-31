# Disposable files through Actvern

This experimental connector performs real filesystem operations. Use a private, local, disposable directory and synthetic text only. The standard launcher and environment factory leave it disabled. There is no directory picker, path environment variable, remote proxy or model tool for file operations.

## Human review

For a real operator decision use the [operator walkthrough](OPERATOR_DEMO.md). The older command below is a fixed scripted exercise and never participates in the human walkthrough.

## Run the example

From the checkout with the existing Python environment activated, run each command separately.

```console
python -m scripts.file_demo
python -m scripts.file_demo --approve-create
```

Each invocation creates a fresh temporary SQLite gateway, workspace, scoped agent and private child directory. The operator seeds input.txt. The SDK uses an in-process HTTP transport through the actual application. It lists and reads the input, prepares a create request and verifies the file is absent while approval is pending. The default command explicitly rejects it. The flag authorizes the fixed example only, creating output.txt containing exactly `Hello from Actvern`. The example verifies readback through the gateway and cleans up its own temporary data. It prints a summary without file contents. No existing account, model key or separate service is needed.

## Operator and agent boundaries

For a custom disposable exercise, create a fresh workspace, stop that app, call `FileDemo.provision(workspace_id, private_temporary_parent)` in trusted Python and supply the resulting object to `create_app(database, bootstrap, files=provision)`. See [the runnable example](../scripts/file_demo.py). Keep the parent private and under operator control for the entire run. Bind any HTTP server explicitly to 127.0.0.1. Provisioning always creates a new child. Only one workspace is enabled per app. Give the agent only the grants it needs.

| Grant | SDK tool_args | Effect |
| --- | --- | --- |
| file.list | Omit | Scan at most 32 entries plus one lookahead. Report eligible filenames and a truncation flag. |
| file.read | {"name":"input.txt"} | Return up to 4096 bytes of UTF-8 text, marked untrusted. Larger or invalid files are rejected. |
| file.create | {"name":"output.txt","content":"Hello"} | Create exclusively after human approval. Accept 1–4096 printable ASCII characters or line feeds. |

Names consist of a lowercase ASCII letter followed by up to 39 lowercase letters, digits, underscores or hyphens and the suffix .txt. Windows device names, path components, alternate streams, links, special files and overwrites are unsupported. No tool deletes or renames files. Workspace policy may hold or deny reads and lists. It can deny creation but cannot remove approval. Replay compares policy decisions only and never touches the directory.

The local stdio bridge exposes file_list, file_read and file_create only when advertised for the scoped agent. Use a stable request_key for create and action_status for known IDs. The dashboard shows the exact untrusted arguments for review. An administrator approves the immutable request ID through the existing inbox or approval endpoint. Do not pass administrator credentials to agents. File contents never supply grants, schemas or approval. A downstream model could still be influenced by untrusted text. Review proposed actions independently.

## Lost responses and crashes

Prepare the handle before submission and privately retain it with the agent and database identity. Use `client.reconcile(handle)` for a read-only lookup. A changed action or parameters with the same key returns 409. A missing record warrants investigation, especially after a restore. Never invent a new key to clear an uncertain result.

- A pending request has no claimed create. Reject it to change intent. Pending file requests carry an internal binding to their request ID, action, arguments and original provision generation. Reprovisioning invalidates them.
- Every admitted file operation commits an `outcome_unknown` record and `tool.claimed` before filesystem I/O. For held actions, the same transaction rechecks the agent, administrator, runtime epoch, expiry, policy, provision and intent, then consumes approval. Only the caller that observed the successful claim commit continues. A later pause cannot cancel a claimed operation.
- A successful close and database commit record executed. A lost HTTP response after that commit is recoverable from this operation's durable record. It describes completion at that time, with no assertion about current file contents.
- A crash after claiming but before the final commit leaves outcome_unknown, even if no write occurred. A partial file can remain. Neither duplicate calls nor restart redispatch the claim. Check the request and audit history. If the original transaction lacks a committed success, keep the operation unresolved for human review and retire the disposable workspace. A filename or matching bytes cannot prove authorship. There is no automatic repair or exactly-once external execution guarantee.

## Offline drain and review

In **Approvals**, choose **Inspect recovery** for an uncertain request.
The walkthrough offers the same view. Check the observation time, request,
attempt, policy and worker. **Refresh evidence** only reads state. A
recorded handler return does not settle the effect. Unconfirmed activity
can mean the caller is alive elsewhere. If the original call finishes,
refresh the request list for its durable result.

**Record unresolved review** appends one administrator observation. A stale
or repeated submission conflicts. If the response is lost, refresh evidence
before doing anything else. The outcome and preceding events stay intact.

1. On the dashboard use **Emergency pause**. This invalidates outstanding
   approvals and prevents new claims. Prevent restarts and keep all other
   operators from resuming the workspace during the drain.
2. Use **Check local file activity** on each paused worker, or query
   `GET /api/recovery/drain` directly with the workspace administrator.
   Check worker IDs and runtime versions. Wait for zero active calls on
   each original worker. A load balancer may repeatedly select the same
   worker. A changed version or missing worker requires investigation.
3. Stop the original workers and confirm their exit independently with
   the process supervisor. Account for every process sharing the database
   and file provision. A snapshot, timeout or lost connection is insufficient.
   Keep the provision out of service. Do not delete the evidence.
4. For a retained disposable database, open the paused workspace in a
   review-only deployment of the gateway without a file provision. Use
   **Inspect recovery** again. Only attest retirement after independently
   verifying the full drain and retiring the provision. The server checks
   the local conditions and records the operator's statement. It cannot
   check other machines. The temporary walkthrough deletes its fixtures
   on exit and is unsuitable for a retained-database rehearsal.

Administrator-only `GET /api/recovery/{id}` returns redacted evidence.
POST to the same path accepts `expected_seq` and reason `reviewed_unresolved`
or `provision_retired`. The latter also requires the observed
`runtime_version` and explicit `offline_confirmed` set to true.
Older claims without attempt metadata cannot receive a retirement record.
Neither operation invokes a tool, releases a claim or changes its outcome.

Completed and uncertain records survive restart with the same database even without remounting. To continue the same demo after a process restart, only a trusted operator can supply the identical FileDemo configuration, including its generation, absolute root and filesystem identity. The example deliberately uses a fresh provision every run. A backup can predate an effect. Never attach a restored database to the prior live directory.

## Limits and verification

Use a trusted local filesystem with stable file IDs and exclusive creation. POSIX uses a directory descriptor and no-follow opens. Windows opens and holds the provision and its private parent with directory-list access and read sharing during each call, rejecting conflicting handles. Reads recheck the current entry and open file identities. Windows still uses path-based opens and higher ancestors are trusted. POSIX descriptor-relative creation can leave an empty file in the original directory if that directory moves before the final identity check. A hostile local writer may still race metadata checks, change bytes in place or manipulate links. A concurrent observer can see a partial create. File fsync does not guarantee directory-entry durability after power loss. A directory allow-list provides no OS sandbox. Do not use untrusted writers, shared folders, network mounts, personal data or a production filesystem.

Scoped request responses and private database backups can contain filenames, content, read results and pending bindings. Protect them accordingly. Audit events and evidence omit connector arguments, paths, content and system error strings. The existing export filters still echo operator input. Never use sensitive values as filters.

Run `python -m unittest discover -s tests -p test_file_demo.py -v`. The subprocess tests terminate workers before creation, after the write and after the final commit. The optional existing MCP suite runs a real stdio client against a loopback gateway. Next steps are OS-enforced isolation, independent operation receipts and a review workflow for unresolved outcomes before considering wider use.
