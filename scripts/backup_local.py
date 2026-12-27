"""Create a verified, non-overwriting backup of a local SQLite database."""
import argparse
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

def backup(source:Path,destination:Path):
    source=source.resolve()
    destination=destination.resolve()
    if source==destination or not source.is_file():
        raise ValueError("Source must be an existing SQLite file different from the destination")
    if destination.exists():raise FileExistsError("Refusing to overwrite an existing backup")
    destination.parent.mkdir(parents=True,exist_ok=True)
    fd,temp_name=tempfile.mkstemp(prefix=".actvern-backup-",suffix=".sqlite3",dir=destination.parent)
    os.close(fd); temporary=Path(temp_name)
    try:
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as incoming,closing(sqlite3.connect(temporary)) as outgoing:
            incoming.backup(outgoing)
            if outgoing.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
                raise RuntimeError("Backup integrity check failed")
        # Atomically reserve destination, then replace the empty file we created.
        # No existing file can be overwritten by this operation.
        with destination.open("xb"):pass
        try:temporary.replace(destination)
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        return destination
    finally:temporary.unlink(missing_ok=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--source",required=True,type=Path)
    parser.add_argument("--destination",required=True,type=Path)
    args=parser.parse_args()
    result=backup(args.source,args.destination)
    print("Verified local backup:",result)
