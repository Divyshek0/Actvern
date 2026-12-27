import sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from scripts.backup_local import backup

class BackupTests(unittest.TestCase):
    def test_backup_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            source=Path(td)/"source.sqlite3";dest=Path(td)/"backups"/"snapshot.sqlite3"
            with closing(sqlite3.connect(source)) as con:
                con.execute("CREATE TABLE example (val TEXT)")
                con.execute("INSERT INTO example VALUES ('original')")
                con.commit()
            backup(source,dest)
            with closing(sqlite3.connect(dest)) as con:
                self.assertEqual(con.execute("SELECT val FROM example").fetchone()[0],"original")
                self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            with self.assertRaises(FileExistsError):backup(source,dest)
            with self.assertRaises(ValueError):backup(source,source)
            self.assertFalse(any(dest.parent.glob(".actvern-backup-*")))
