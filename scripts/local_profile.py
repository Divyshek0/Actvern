"""Private, single-writer SQLite profiles for the foreground launcher."""
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import stat
import sys
import tempfile
import sqlite3

from alembic import command
from alembic.config import Config
from app.audit_evidence import EvidenceSigner
from app.store import SCHEMA_REVISION, metadata

ROOT = Path(__file__).resolve().parents[1]
if getattr(sys, "frozen", False) and sys.platform == "darwin":
    # PyInstaller's .app keeps real data here, with links from Frameworks.
    ROOT = Path(sys.executable).resolve().parents[1] / "Resources"


class LocalError(RuntimeError):
    pass


def profile_path():
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            raise LocalError("Local AppData is unavailable.")
        parent = Path(base)
    elif sys.platform == "darwin":
        parent = Path.home() / "Library" / "Application Support"
    elif sys.platform.startswith("linux"):
        parent = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    else:
        raise LocalError("No saved profile location for this platform.")
    return parent / "Actvern-Local-v1"


def check_path(folder):
    if (not folder.is_absolute() or str(folder).startswith(("//", "\\\\"))
            or ".." in folder.parts or "?" in str(folder) or "://" in str(folder)):
        raise LocalError("Use an absolute local profile path.")
    for path in (*reversed(folder.parents), folder):
        if path.is_symlink() or path.is_junction():
            raise LocalError("Profile path contains a link or junction.")


def check_files(folder):
    info = folder.lstat()
    if os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise LocalError("A private owner-only directory is required.")
    for path in folder.iterdir():
        info = path.lstat()
        if (path.name not in {"profile", "local.db", "local.db-journal", "local.db-wal", "local.db-shm"}
                or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise LocalError("Unexpected profile entry. Inspect the directory offline.")


def lock(handle):
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise LocalError("Cannot lock profile. Check for a running instance.") from None


def verify_schema(db):
    # Never create an empty replacement or silently migrate a saved profile.
    connection = sqlite3.connect(db.as_uri() + "?mode=rw", uri=True)
    try:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not set(metadata.tables).union({"alembic_version"}) <= tables:
            raise LocalError("Incomplete local schema. Preserve the directory for offline recovery.")
        if connection.execute("SELECT version_num FROM alembic_version").fetchall() != [(SCHEMA_REVISION,)]:
            raise LocalError("Unexpected schema version. Back up the profile before upgrading.")
    finally:
        connection.close()


@contextmanager
def profile(folder=None, *, initialize=False, secret=None):
    if folder is None:
        with tempfile.TemporaryDirectory(prefix="actvern-local-") as temp:
            # macOS temporary paths can start with the system /var symlink.
            with profile(Path(temp).resolve() / "session", initialize=True,
                         secret=secrets.token_urlsafe(32)) as session:
                yield session
        return
    if not secret or not 32 <= len(secret) <= 128 or not secret.isascii() or not all(
            33 <= ord(c) <= 126 for c in secret):
        raise LocalError("Use an existing random 32–128 character printable ASCII secret without spaces.")
    check_path(folder)
    if initialize:
        folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    check_files(folder)
    db = folder / "local.db"
    pin = ("actvern-v1 " + EvidenceSigner(secret).identity["fingerprint"]).encode()
    with (folder / "profile").open("x+b" if initialize else "r+b") as handle:
        lock(handle)
        if initialize:
            cfg = Config()
            cfg.set_main_option("script_location", str(ROOT / "migrations").replace("%", "%%"))
            cfg.attributes["local_database"] = str(db)
            command.upgrade(cfg, "head")
        elif not secrets.compare_digest(handle.read(len(pin)+1), pin) or not db.is_file():
            raise LocalError("Profile incomplete or operator secret incorrect. No automatic repair.")
        verify_schema(db)

        def ready():
            if initialize:
                handle.write(pin)
                handle.flush()
                os.fsync(handle.fileno())
        yield db, secret, ready
