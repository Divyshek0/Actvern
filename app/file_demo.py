"""First-party disposable file demo. The operator owns the parent and its ancestors."""
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import islice
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile

from pydantic import BaseModel, ConfigDict, Field, field_validator

FILE_ACTIONS = {"file.list", "file.read", "file.create"}
NAME = r"^[a-z][a-z0-9_-]{0,39}\.txt$"
LIMIT = 4096
RESERVED = {"con", "prn", "aux", "nul"} | {f"{p}{i}" for p in ("com","lpt") for i in range(10)}


def valid_name(name):
    return re.fullmatch(NAME, name) is not None and name[:-4] not in RESERVED


class FileRead(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(pattern=NAME)

    @field_validator("name")
    @classmethod
    def portable(cls, value):
        if not valid_name(value):
            raise ValueError("Unsupported demo filename")
        return value


class FileCreate(FileRead):
    content: str = Field(min_length=1, max_length=LIMIT, pattern=r"^[\x20-\x7e\n]+$")


def identity(info):
    return info.st_dev, info.st_ino


def safe_type(info, directory=False):
    if getattr(info, "st_file_attributes", 0) & getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400):
        return False
    if directory:
        return stat.S_ISDIR(info.st_mode)
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= LIMIT


@contextmanager
def pin_windows_directory(path):
    """Keep the provision or its private parent from being renamed during a call."""
    import ctypes
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    create.restype = w.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (w.HANDLE,)
    close.restype = w.BOOL
    # FILE_LIST_DIRECTORY | READ_ATTRIBUTES, share read only, OPEN_EXISTING, BACKUP_SEMANTICS |
    # OPEN_REPARSE_POINT. Refuse a conflicting open instead of falling back.
    handle = create(str(path), 0x81, 1, None, 3, 0x02000000 | 0x00200000, None)
    if handle == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not safe_type(path.lstat(), directory=True):
            raise PermissionError("Unsupported directory")
        yield
    finally:
        close(handle)


@dataclass(frozen=True)
class FileDemo:
    workspace: str
    root: Path
    device: int
    inode: int
    generation: str

    @classmethod
    def provision(cls, workspace, parent):
        """Trusted operator only. Never adopt an existing directory or accept an agent path."""
        parent = Path(parent).absolute()
        if not safe_type(parent.lstat(), directory=True):
            raise ValueError("Expected a private temporary directory")
        root = Path(tempfile.mkdtemp(prefix="actvern-files-", dir=parent.resolve(strict=True)))
        info = root.lstat()
        if not info.st_ino or not safe_type(info, directory=True):
            raise ValueError("Unsupported filesystem")
        return cls(workspace, root, *identity(info), secrets.token_hex(16))

    def check_root(self):
        info = self.root.lstat()
        if not safe_type(info, directory=True) or identity(info) != (self.device,self.inode):
            raise PermissionError("File demo unavailable")

    @contextmanager
    def directory(self):
        self.check_root()
        if os.name == "nt":
            with pin_windows_directory(self.root.parent), pin_windows_directory(self.root):
                self.check_root()
                yield None
            return
        fd = os.open(self.root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
        try:
            if identity(os.fstat(fd)) != (self.device,self.inode):
                raise PermissionError("Directory changed")
            yield fd
        finally:
            os.close(fd)

    def run(self, action, args):
        with self.directory() as directory:
            if action == "file.list":
                with os.scandir(self.root if directory is None else directory) as entries:
                    batch = list(islice(entries, 33))
                    names = sorted(e.name for e in batch[:32] if valid_name(e.name)
                                   and safe_type(os.stat(e.path, follow_symlinks=False) if directory is None
                                                 else e.stat(follow_symlinks=False)))
                return {"untrusted": True, "names": names, "truncated":len(batch)>32}
            if action not in {"file.read","file.create"}:
                raise ValueError("Unknown operation")
            creating = action == "file.create"
            data = (FileCreate if creating else FileRead).model_validate(args)
            path = self.root / data.name if directory is None else data.name
            flags = getattr(os,"O_BINARY",0) | getattr(os,"O_NOFOLLOW",0) | getattr(os,"O_NONBLOCK",0)
            if creating:
                flags |= os.O_WRONLY | os.O_CREAT | os.O_EXCL
            else:
                before = os.stat(path, dir_fd=directory, follow_symlinks=False)
                if not safe_type(before):
                    raise PermissionError("Unsupported file")
            self.check_root()
            fd = os.open(path, flags, 0o600, dir_fd=directory)
            try:
                self.check_root()
                opened = os.fstat(fd)
                if not safe_type(opened):
                    raise PermissionError("Unsupported file")
                if creating:
                    raw = data.content.encode("ascii")
                    if os.write(fd, raw) != len(raw):
                        raise OSError("Incomplete write")
                    os.fsync(fd)
                    return {"created":True,"bytes":len(raw)}
                current = os.stat(path, dir_fd=directory, follow_symlinks=False)
                if (not safe_type(current) or identity(current) != identity(opened)
                        or identity(before) != identity(opened)):
                    raise PermissionError("File changed")
                raw = os.read(fd, LIMIT+1)
                if len(raw)>LIMIT or len(raw)!=opened.st_size:
                    raise ValueError("Invalid file size")
                return {"untrusted":True,"text":raw.decode("utf-8")}
            finally:
                os.close(fd)
