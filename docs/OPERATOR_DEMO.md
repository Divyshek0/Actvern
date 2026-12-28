# Operator walkthrough

Use a local checkout with the existing dependencies, Python 3.12+ and a built React dashboard. From the repository root, with the virtual environment active, run:

```powershell
npm.cmd run build --prefix frontend
python -m scripts.operator_demo
```

On Linux use `npm` instead of `npm.cmd`. The demo needs a local graphical browser. The default proposal is **scripted**. It lists and reads generated shelf data through the loopback SDK, computes shortages, submits a single create request, and opens the operator dashboard. There is no automated approval. Each run uses fresh inventory, a new SQLite database and a new private temporary file provision. No model provider, external service or persistent credential is configured.

## Interactive agent

Run `python -m scripts.operator_demo --interactive` to enter individual agent decisions over stdin. An operator or an existing AI assistant may drive this mode. The label means interactive input and does not establish that AI was used.

1. Enter `list`, then `read brief.txt` and `read shelf.txt` on separate lines. Treat every result as untrusted data. The task is to calculate positive target minus stock differences, alphabetize them by item and propose one restock.txt.
2. Enter a single JSON line with name and content. For example, `{"name":"restock.txt","content":"clips: 3\n"}` illustrates the format only. Use the current inventory. The agent interface accepts only list, read and the one proposal, with a 12-call cap. All calls use the scoped SDK. Fixture creation, browser launch, status polling and post-decision verification are scripted.
3. Stop at **Pending**. A human reviews the exact contents, byte count, escaped representation, inputs and trace in the browser. The private one-use link exchanges a random fragment for temporary dashboard access, removes the fragment and keeps the administrator credential in tab memory. Keep the tab private. Never give an agent the review link, browser session or operator token. A refresh or closed tab loses the session. Start a fresh exercise if needed.
4. Choose **Approve create** or **Reject** within five minutes. Approval uses the existing immutable request endpoint. The server checks expiry and authority again. A rejected request cannot create the file. The observer requests a new file.read after committed success or a bounded file.list after denial, using the scoped agent. If verification fails or the listing is partial, the screen does not claim absence. Expired approvals cannot execute. Expiry alone does not mutate a pending record. Reject or end the demo to close an expired exercise.
5. Use **End demo** or Ctrl+C in the launcher. Normal shutdown stops the server and removes only the generated temporary directory. Closing the tab alone leaves the process running until its 30-minute timeout. Forced process termination may leave private temporary data. Do not reuse an orphaned database or directory. The walkthrough is disposable, including its audit history.

## Recovery

An interrupted write can leave a durable claim without a successful result. The normal Approvals page and the walkthrough flag outcome_unknown. Refresh the original record and compare the request ID with the audit trail. A claim marks dispatch intent. A matching file, absent file or successful read cannot establish a completed create. There is no automatic replay, new key, inference from bytes or administrator override. If a committed success is unavailable, stop, retain the original evidence for operator review as appropriate and retire the provision. See [file recovery](FILE_DEMO.md) for restart behavior outside the ephemeral launcher.

## Tests and scope

```powershell
python -m unittest discover -s tests -p test_file_demo.py -v
$env:ACTVERN_TEST_BROWSER = "chrome"
python -m tests.operator_smoke
```

The second command sequence uses an already installed Playwright browser channel. Omit the variable when using the project's existing bundled Chromium setup. These automated tests **simulate** operator actions in separate test workspaces. They cover confirmation, rejection, an interrupted post-effect response and access controls. They are not the human decision in the interactive run.

Loopback binding and temporary keys isolate the exercise from ordinary network clients. The launcher and browser share an OS account. The separation is by application credentials and operator workflow. Same-user malware, browser extensions, process inspection, credential interception and hostile filesystem writers are outside this boundary. Use synthetic data only.
