"""Assemble an allowlisted developer ZIP or a native one-folder preview."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from scripts.local_app import dashboard_assets
from scripts.local_profile import ROOT

MODULES = (
    "app/__init__", "app/audit_evidence", "app/compatibility", "app/file_demo",
    "app/identity", "app/local_management", "app/main", "app/model_adapter",
    "app/policy", "app/recovery", "app/request_guard", "app/runtime_controls", "app/store",
    "app/tool_catalog", "app/tool_registry", "scripts/local_app", "scripts/local_profile", "scripts/desktop",
    "migrations/env", "migrations/versions/0001_workspace_isolated_workspace_schema",
    "migrations/versions/0002_agent_console", "migrations/versions/0003_local_policy",
    "migrations/versions/0004_runtime_controls", "migrations/versions/0005_policy_cases",
)
ENTRY = """import sys
from pathlib import Path

sys.dont_write_bytecode = True
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from scripts.desktop import main
raise SystemExit(main())
"""


def stage(folder):
    paths = [name + ".py" for name in MODULES]
    paths += ["frontend/dist/index.html", "requirements.txt"]
    paths += ["frontend/dist" + asset for asset in sorted(dashboard_assets())]
    folder.mkdir()
    for name in paths:
        src = ROOT / name
        if src.resolve() != src or not src.is_file() or src.stat().st_nlink != 1:
            raise ValueError("Missing or linked package input: " + name)
        dest = folder / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    (folder / "scripts/__init__.py").touch()
    (folder / "Actvern.pyw").write_bytes(ENTRY.encode())
    paths += ["scripts/__init__.py", "Actvern.pyw"]
    hashes = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in paths}
    (folder / "manifest.json").write_text(json.dumps(hashes, sort_keys=True, indent=2), encoding="utf-8")
    return sorted(paths + ["manifest.json"])


def archive(folder, paths, output):
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name in paths:
            item = zipfile.ZipInfo("Actvern/" + name)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            bundle.writestr(item, (folder / name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED)


def native_command(target):
    return [sys.executable, "-I", "-m", "PyInstaller", "--onedir", "--windowed",
            "--name", "Actvern", "--noupx", "--distpath", str(target),
            "--add-data", "frontend/dist:frontend/dist", "--add-data", "migrations:migrations",
            "--collect-submodules", "uvicorn", "--hidden-import", "sqlalchemy.dialects.sqlite",
            "--hidden-import", "alembic.ddl.sqlite", "--exclude-module", "psycopg", "Actvern.pyw"]


def executable(target):
    if sys.platform == "darwin":
        return target / "Actvern.app/Contents/MacOS/Actvern"
    return target / "Actvern" / ("Actvern.exe" if sys.platform == "win32" else "Actvern")


def build(output, native=False):
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError("Choose a new output path")
    with tempfile.TemporaryDirectory(prefix="actvern build ") as temp:
        work = Path(temp).resolve()
        folder = work / "source"
        paths = stage(folder)
        if native:
            dist = work / "bundle"
            subprocess.run(native_command(dist), cwd=folder, check=True)
            product = dist / ("Actvern.app" if sys.platform == "darwin" else "Actvern")
            # Only publish a tree that can start without the staging directory.
            relocated = work / "relocated preview"
            relocated.mkdir()
            product.rename(relocated / product.name)
            command = [str(executable(relocated))]
        else:
            package = work / "Actvern.zip"
            archive(folder, paths, package)
            relocated = work / "relocated preview"
            with zipfile.ZipFile(package) as bundle:
                bundle.extractall(relocated)
            command = [sys.executable, "-I", "-B", str(relocated / "Actvern/Actvern.pyw")]
        subprocess.run(command + ["--self-test"], cwd=work, check=True, timeout=100)
        output.parent.mkdir(parents=True, exist_ok=True)
        if native:
            shutil.copytree(relocated, output, symlinks=True)
        else:
            with output.open("xb") as dest, package.open("rb") as source:
                shutil.copyfileobj(source, dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New ZIP file or new native output directory")
    parser.add_argument("--native", action="store_true", help="Require an existing PyInstaller installation")
    args = parser.parse_args()
    build(args.output, args.native)
    print("Relocated desktop self-test passed.", args.output)
