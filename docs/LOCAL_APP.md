# Actvern Local · Phase 14 source preview

This foreground app runs the React console and Python gateway together. Everything in the workspace is synthetic. Use a private, trusted development machine with local storage. Keep the existing Windows launcher, credential files and Phase 13 file demo separate.

## Run and stop

1. Start in the repository root with the project's existing Python environment active (target Python 3.12+). With existing frontend dependencies, run `npm run build --prefix frontend` after updating the source. Node is only needed for building. The launcher never installs dependencies.
2. Run `python -m scripts.local_app` from a private interactive terminal. Use the exact printed `http://127.0.0.1:<port>/local` in a trusted browser. Compare the port before typing the 16-character pairing code. Never paste a root secret into this page. The code lasts two minutes, allows five attempts and succeeds once. After five errors, interrupt and restart.
3. In **Agents**, customer.read is selected initially. Also select customer.update and register a test agent. In **Playground**, request customer.update to inactive. Inspect the pending parameters in **Approvals** and choose Reject or Approve. Check **Audit**, then request customer.read in Playground. A valid approval changes the synthetic status. Rejection leaves it unchanged. The app makes no operator decisions.
4. Use **Stop Actvern** and confirm, or press Ctrl+C in the terminal. Wait for terminal confirmation. Closing or refreshing the tab loses access without stopping the process. Restart to pair again. An unpaired launch expires after two minutes. A paired launch ends after at most about a day. No background installation, system service, autostart or firewall change.

By default a new temporary directory holds SQLite and a profile marker. Normal shutdown removes it **including audit history**. Forced termination, power loss and cleanup errors can leave residual files in the OS temporary location. Inspect only the specific stopped session's directory before manual cleanup. Deletion is not secure erasure. Browser exports and copied values are outside launcher cleanup.

## Browser recovery

- **Paired, but the dashboard did not load.** Choose **Retry workspace load**. Only workspace reads repeat. This requires the original tab to have received the pairing response. If the response itself was lost, stop the launcher and start again.
- **Direct tool response lost.** In Playground, choose **Check original request**. The tab keeps the original agent token, request key and exact parameters in memory and calls the read-only lookup endpoint. Editing the form cannot change that lookup. If nothing is visible, check audit and wait. A missing record does not prove the action never ran. Forgetting a lookup, disconnecting or reloading loses the browser checkpoint. For durable recovery use a [prepared SDK request](LOCAL_VALIDATION.md#when-a-response-is-lost).
- **Approval response lost.** The dashboard refreshes the inbox without submitting another decision. If refresh fails, use **Refresh** before acting. Select **View trace** on a request to inspect just its audit events. The browser disables approval at the displayed deadline. The gateway independently checks expiry and all authorizations.

**Approvals** lists pending and uncertain requests separately from recent history. Use **Older requests** and **Newer requests** to navigate 25 items per page. Refresh returns to the first page. Decisions can change between reads. Expired holds remain visible until resolved. Never replay an uncertain file creation.

## Explicit saved mode

Only use this with an **existing dedicated high-entropy test secret** (32–128 printable ASCII characters without spaces). Otherwise use temporary mode. Run `python -m scripts.local_app --init` once, then `python -m scripts.local_app --resume` with the same secret entered at the hidden terminal prompt. No auto-adoption, key generation for saved use, credential reset or automatic migration of an existing profile. Do not reuse credentials from another installation.

The fixed leaf is `Actvern-Local-v1`. Windows uses [Local AppData](https://learn.microsoft.com/en-us/windows/win32/shell/knownfolderid) via LOCALAPPDATA. Linux uses an absolute [XDG_DATA_HOME](https://specifications.freedesktop.org/basedir/latest/) or ~/.local/share. macOS targets [~/Library/Application Support](https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/FileSystemProgrammingGuide/FileSystemOverview/FileSystemOverview.html). Use actual local volumes. UNC paths are rejected but mapped drives, network mounts, synced folders and redirected temp or home directories cannot be reliably detected.

- Initialization requires a new directory. The marker is a public evidence-key fingerprint and a cooperating launcher lock. It allows offline guessing of weak secrets. The DB contains administrator and agent token hashes, policies, synthetic requests, results and audit data. Files are unencrypted. The marker does not authenticate DB contents. Backups need equivalent protection.
- Resume checks the fingerprint, expected table set and revision, then uses existing policy validation and audited admin recovery before browser pairing. Even a failed pairing after recovery invalidates old local admin sessions. Agents retain their original grant, expiry and revocation state. The gateway stays closed to agents until pairing. On a lost response use the original agent and prepared SDK handle with `reconcile` or inspect status and audit. Never infer execution from a timeout or repeat an uncertain operation.
- Missing or damaged state requires offline investigation. Stop the process, preserve the entire profile including any SQLite sidecars and consult the recovery documentation before repair. Do not delete the lock marker to bypass a failure. To retire a profile, stop first and deliberately archive or remove only the dedicated directory shown by this launcher. There is no automatic purge of saved data.

## Boundaries and decisions

**Listener.** A single pre-bound IPv4 loopback socket uses an OS-selected port and Windows exclusive binding where applicable. The launcher disables proxy header trust, WebSockets and access logs. It waits for startup and a database health check, then prints the address. Shutdown requests Uvicorn draining with a 15-second graceful timeout, joins the worker and disposes the store before releasing the profile. This timeout is not a hard process deadline. See [Uvicorn server behavior](https://uvicorn.dev/server-behavior/) and [ASGI lifespan](https://asgi.readthedocs.io/en/latest/specs/lifespan.html).

**Browser boundary.** Loopback can still be reached by hostile pages or local programs. See [GitHub Security Lab on DNS rebinding](https://securitylab.github.com/advisories/GHSL-2024-096_homepage/) and [OWASP source-origin checks](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html#identifying-source-origin-via-originreferer-header). Require one exact numeric Host including port. Reject null, duplicate or mismatched Origin, duplicate Authorization and cross-site Fetch Metadata. All operator mutations, pairing and stop require the exact HTTP Origin even with Referer. No CORS opt-in or cookie authentication.

**SDK exception.** Missing Origin conveys no trust. Only agent POSTs to /api/actions, /api/actions/lookup and /api/chat can omit it, with application/json, explicit Bearer, no cookies, Referer or Fetch Metadata, and independent gateway authentication. Chat remains disabled. Non-browser clients can forge headers. Neither knowledge of the port nor a matching Origin authorizes an action.

**Authority.** The root stays in-process. The pairing credential travels in Authorization, never the launch URL. A successful pairing returns a workspace admin bearer to React memory. Treat terminal scrollback, browser extensions, developer tools and clipboard as sensitive. The app exposes the pairing page, its indexed JS/CSS, health and config, then authenticated gateway routes after pairing. Legacy/demo, documentation, identity exchange and bootstrap routes are blocked on this listener. No file connector, OIDC, adapter or remote database is configured from environment. Existing SDK and adapter restrictions stay in place.

**Storage and process.** The launcher checks for obvious links, junctions, unexpected files and hardlinked entries. POSIX uses a private profile directory and advisory lock. Windows depends on inherited ACLs and byte-range locking. Checks can race replacements. Same-user processes can modify files, observe credentials, exhaust pairing attempts or interfere with local traffic. Trust the checkout, dependencies, browser, OS user and temporary directory. No OS sandbox, tamper-proof audit, TLS, exactly-once external execution or production guarantee.

## Packaging research and next gates

| Option | Tradeoff |
| --- | --- |
| Foreground Python and system browser, implemented | Reuses one gateway and compiled SPA without a second process manager. Requires a prepared checkout and a trustworthy browser. |
| [PyInstaller](https://pyinstaller.org/en/stable/operating-mode.html) one-folder build | First packaging candidate. Build per OS and architecture, include dashboard assets, migrations and dynamic imports, then test relocation. A single-file bundle adds runtime extraction and cleanup concerns. |
| [Tauri sidecar](https://v2.tauri.app/develop/sidecar/) | Native shell and window lifecycle, with target-specific Python executables, Rust tooling and another permission and process boundary to maintain. Defer until browser limitations justify it. |

Evaluate [Windows AppContainer](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation), [Flatpak permissions](https://docs.flatpak.org/en/latest/sandbox-permissions.html) and [macOS App Sandbox](https://developer.apple.com/documentation/security/app-sandbox/) separately. Test local browser connectivity and file access under actual restrictions. Flatpak network sharing grants more than this listener needs. No capabilities or exceptions were requested. Before distribution, test clean-account startup, native paths, permission failures, shutdown, signing, macOS notarization and upgrades on each target.

## Validation

Run `python -m unittest discover -s tests`, then with the dashboard built and an existing Playwright browser run `python -m tests.local_app_smoke`, `python -m tests.operator_smoke` and `python tests/react_smoke.py`. Set ACTVERN_TEST_BROWSER to chrome for an existing Chrome installation. All operator clicks in these checks are simulated.

Windows 11, Python 3.14.0, existing Chrome and disposable fixtures were used locally. The React build and all 88 unittest cases passed, including 16 local runtime tests. Those exercised the socket, origin and SDK rules, pairing contention and expiry, health-probe failure, simulated interruption, profile locks, hardlinks, migration failure, missing tables, admin replacement, paused recovery and sensitive value checks. The existing React smoke and three Phase 13 browser cases (approve, reject, interrupted) also passed. No live model or PostgreSQL backend was used.

The local browser test captured the following independent synthetic requests. Each pending audit contained only policy.evaluated. The test waits for the decision response and UI notice, then refreshes audit for the same request ID before a new gateway read. A pending refresh can otherwise satisfy an unqualified audit-response wait.

| Request prefix | Button and POST value | Status and later events in chronological order | customer.read |
| --- | --- | --- | --- |
| 9e4b90c7 | Reject, false | denied, approval.denied with reason rejected, no tool execution | active |
| ced6c82a | Approve, true | executed, approval.granted then tool.executed | inactive |

The earlier failing test clicked Reject but expected the success notice. The first failed audit assertion did not retain its response, so the exact response it observed cannot be proved. The corrected checks require both snapshots and the final state.

Native Linux and macOS execution, signed packages, interactive secret entry and hard process termination remain unverified. Platform path tests simulate selection only. CI is configured to exercise the runtime on Linux and Windows after review. No macOS job is implied.
