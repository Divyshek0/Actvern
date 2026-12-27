# Actvern

An experimental, self-hostable governance and testing platform for AI agents, aimed at individual developers and small teams.

**Development status:** local proof of concept, with workspace isolation, PostgreSQL persistence and an optional model/identity integration. Do not deploy publicly or use real customer data, production credentials or live tools. This is not a production security guarantee.

## End-to-end demo

1. The bootstrap administrator creates an isolated demo workspace; Actvern issues a workspace administrator credential once.
2. A workspace administrator registers an agent with limited grants and a time-to-live.
3. The agent requests a synthetic customer operation:
   - `customer.read`: allowed if granted, then executed and audited.
   - `customer.update`: waits for administrator approval (five-minute expiry).
   - `customer.delete`: denied; no destructive tool implementation exists.
4. The administrator approves or rejects the exact immutable pending action. The server rechecks the agent's credential, policy and approval expiry before executing.
5. Each workspace has its own mock record, requests and audit history. The bootstrap token cannot read workspace data; a workspace administrator cannot see or approve another workspace's operations.

The Phase 3 dashboard creates a workspace, then lets you register an agent in the Agent registry. The legacy demo is still available at /demo. Tokens are held in memory in the tab; closing it loses that demo session. Workspace administrator tokens expire after 24 hours, and agent credentials expire after one hour by default. There is no account recovery/renewal mechanism yet.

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

The default database is `data/demo-v3.sqlite3` and is created locally. Older local demo databases are not modified automatically. Use the new default for a clean v3 demo, or migrate a disposable database deliberately with Alembic.

## React dashboard

Install Node 22 or later and build the frontend:

```bash
cd frontend
npm ci
npm run build
cd ..
```

The FastAPI app serves the compiled dashboard at /. If the frontend is not built, the legacy console is served instead. For frontend development, run `npm run dev` in frontend while the API runs on port 8000. The Vite proxy connects to the local API. Never publish the local prototype directly to the internet.

The dashboard includes workspace overview, agent registration and revocation, approval inbox, audit events, direct tools and a chat playground. Direct tools work without a model key.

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

The GitHub workflow runs the same suites using SQLite and PostgreSQL, migration drift checks, and a real browser smoke test. PostgreSQL tests use isolated temporary schemas on an explicitly provisioned test database. Browser tests use a fresh SQLite file and synthetic credentials.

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
