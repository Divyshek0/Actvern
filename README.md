# Actvern

An experimental, self-hostable governance and testing platform for AI agents, aimed at individual developers and small teams.

**Development status:** local proof of concept, with Phase 2 workspace isolation and PostgreSQL-ready persistence. Do not deploy publicly or use real customer data, production credentials or live tools. This is not a production security guarantee.

## End-to-end demo

1. The bootstrap administrator creates an isolated demo workspace; Actvern issues a workspace administrator credential once.
2. A workspace administrator registers an agent with limited grants and a time-to-live.
3. The agent requests a synthetic customer operation:
   - `customer.read`: allowed if granted, then executed and audited.
   - `customer.update`: waits for administrator approval (five-minute expiry).
   - `customer.delete`: denied; no destructive tool implementation exists.
4. The administrator approves or rejects the exact immutable pending action. The server rechecks the agent's credential, policy and approval expiry before executing.
5. Each workspace has its own mock record, requests and audit history. The bootstrap token cannot read workspace data; a workspace administrator cannot see or approve another workspace's operations.

The dashboard creates a new workspace and a demo agent when you click **Create workspace & agent**. Tokens are held in memory in the tab; closing it loses that demo session. Workspace administrator tokens expire after 24 hours, and agent credentials expire after one hour by default. There is no account recovery/renewal mechanism yet.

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

Open http://127.0.0.1:8000 and paste the generated token. Test the three operations, resolve the pending update, and inspect the audit trail. The API reference is available at /docs.

The default database is `data/demo-v2.sqlite3` and is created locally. The older Phase 1 database is intentionally not mutated or imported; it is a disposable synthetic dataset. A legacy database passed to the new app fails without data changes.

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
- Temporary HTML/CSS/JavaScript demo console; React and TypeScript management UI are planned.
- Composite foreign keys enforce workspace-owned agents and customers at the database layer. Queries are scoped to the authenticated workspace; PostgreSQL row-level security is not yet enabled.
- PostgreSQL row locks and transactions protect concurrent decisions and repeated request keys. SQLite serializes write transactions in the demo.

See [roadmap](docs/ROADMAP.md) and [security boundaries](docs/SECURITY.md).

## License

License selection is pending project-owner confirmation. Do not assume commercial or redistribution permission until a license is added.
