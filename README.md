# Actvern

An experimental, self-hostable governance and testing platform for AI agents, aimed at individual developers and small teams.

**Development status:** local proof of concept. Do not deploy this version publicly or use it with real customer data, real credentials, or production tools. This is not an enterprise security product or a guarantee of agent safety.

## First milestone

An administrator registers a demo agent and receives a scoped bearer token. The agent requests one of three synthetic operations:

- `customer.read`: allowed if granted; executes and records an audit event.
- `customer.update`: requires explicit administrator approval before changing the mock record.
- `customer.delete`: denied; there is no destructive tool implementation.

Requests are server-authorized. An agent cannot approve its own operation; revoked agents cannot execute pending requests; duplicate request keys do not repeat a mock tool action. The datastore and audit trail are transactional for this local demo.

## Run locally

Python 3.12+, from the project directory:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export ACP_ADMIN_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
printf 'Demo token: %s\n' "$ACP_ADMIN_TOKEN"
uvicorn app.main:from_environment --factory --host 127.0.0.1 --port 8000
```

On Windows PowerShell, use `.venv\Scripts\Activate.ps1` and set the environment variable with:

```powershell
$env:ACP_ADMIN_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:ACP_ADMIN_TOKEN
uvicorn app.main:from_environment --factory --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000, paste the generated token, register a demo agent, then test read, update and delete. Approve or deny the pending update in the request list. Open /docs for the API reference. The dashboard keeps tokens only in memory until the tab closes.

By default, the service creates `data/demo.sqlite3`. Set `ACP_DB` to a different local file path to start an isolated demo. Never commit the database or administrator tokens.

## Tests

```bash
python -m unittest discover -s tests -v
```

## Architecture

```
Demo agent -> authenticated gateway -> deterministic policy
                                |-> deny + audit
                                |-> pending approval -> administrator resolves
                                |-> mock action + audit
```

- FastAPI for the typed HTTP API.
- SQLite for the first portable, single-process demo.
- Dependency-free HTML/CSS/JS for a thin interactive test console. React/TypeScript planned for the full management UI.
- No external model calls or real tool connectors.

The next stage will migrate storage to PostgreSQL, add organization isolation and a durable approval lifecycle, replace the local administrator token with a mature identity integration, and introduce versioned policies and safe trace replay. See [roadmap](docs/ROADMAP.md) and [security boundaries](docs/SECURITY.md).

## License

License selection is pending project-owner confirmation. Do not assume commercial or redistribution permission until a license is added.
