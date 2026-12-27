import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from app.store import make_engine, SCHEMA_REVISION

class RuntimeMigrationTests(unittest.TestCase):
    def test_prior_workspace_upgrades_without_data_loss(self):
        with tempfile.TemporaryDirectory() as temp:
            db=str(Path(temp)/"prior.sqlite3")
            config=Config("alembic.ini")
            with patch.dict("os.environ",{"ACP_DATABASE_URL":db}):
                command.upgrade(config,"0003_local_policy")
                engine=make_engine(db)
                try:
                    with engine.begin() as con:
                        con.execute(text("INSERT INTO workspaces (id,name,created_at) VALUES ('old','Existing workspace',1)"))
                    command.upgrade(config,"head")
                    command.check(config)
                    with engine.connect() as con:
                        self.assertEqual(con.execute(text("SELECT version_num FROM alembic_version")).scalar_one(),SCHEMA_REVISION)
                        self.assertEqual(con.execute(text("SELECT name FROM workspaces")).scalar_one(),"Existing workspace")
                        row=con.execute(text("SELECT workspace_id,paused,action_limit,chat_limit FROM runtime_controls")).one()
                        self.assertEqual(tuple(row),("old",0,120,10))
                finally:
                    engine.dispose()
