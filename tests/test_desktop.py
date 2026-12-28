"""Packaging and lifecycle tests. No real user profiles or browser launch."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from scripts import build_desktop as builder
from scripts.local_profile import ROOT


class PackageTests(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.work = Path(base.name).resolve()
        source = self.work / "input"
        self.source = source
        web = source / "frontend/dist"
        (web / "assets").mkdir(parents=True)
        (web / "index.html").write_text('<meta name="actvern-local"><script src="/assets/ui.js"></script>')
        (web / "assets/ui.js").write_bytes(b"test")
        for name in builder.MODULES:
            path = source / (name + ".py")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((ROOT / (name + ".py")).read_bytes())
        (source / "requirements.txt").write_bytes(b"")
        self.enterContext(patch.object(builder, "ROOT", source))
        self.enterContext(patch("scripts.local_app.WEB", web))

    def test_allowlist_manifest_and_repeatability(self):
        for name in (".env", "local.db", "app/untracked.py", "migrations/versions/untracked.py",
                     "frontend/dist/assets/private.js", "frontend/dist/assets/ui.js.map"):
            (self.source / name).write_bytes(b"private-fixture")
        folder = self.work / "stage"
        paths = builder.stage(folder)
        first = self.work / "preview.zip"
        second = self.work / "second.zip"
        builder.archive(folder, paths, first)
        builder.archive(folder, paths, second)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        with zipfile.ZipFile(first) as package:
            manifest = json.loads(package.read("Actvern/manifest.json"))
            self.assertEqual(set(paths), set(manifest) | {"manifest.json"})
            for name, digest in manifest.items():
                data = package.read("Actvern/" + name)
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                self.assertNotIn(b"private-fixture", data)
            self.assertIn("frontend/dist/assets/ui.js", manifest)
            self.assertIn("migrations/env.py", manifest)
            self.assertIn("scripts/desktop.py", manifest)

    def test_reject_hardlinked_input(self):
        (self.work / "alias").hardlink_to(self.source / "requirements.txt")
        with self.assertRaisesRegex(ValueError, "linked"):
            builder.stage(self.work / "stage")

    def test_failed_smoke_never_publishes_or_overwrites(self):
        dest = self.work / "result.zip"
        with patch.object(builder.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "fixture")):
            with self.assertRaises(subprocess.CalledProcessError):
                builder.build(dest)
        self.assertFalse(dest.exists())
        dest.write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            builder.build(dest)
        self.assertEqual(dest.read_bytes(), b"original")

    def test_native_layout(self):
        for platform, suffix in (("darwin", "Actvern.app/Contents/MacOS/Actvern"),
                                 ("linux", "Actvern/Actvern"), ("win32", "Actvern/Actvern.exe")):
            with patch.object(sys, "platform", platform):
                self.assertEqual(builder.executable(self.work), self.work / suffix)
        args = builder.native_command(self.work)
        self.assertIn("--onedir", args)
        self.assertIn("--windowed", args)
        self.assertIn("migrations:migrations", args)
        self.assertIn("frontend/dist:frontend/dist", args)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        from scripts import desktop
        self.runtime = desktop.Runtime()
        self.session = SimpleNamespace(paired=threading.Event(), stop=threading.Event(),
                                       deadline=float("inf"), attempts=5)
        self.entered = threading.Event()
        self.cleaned = threading.Event()

        @contextmanager
        def fixture(**kwargs):
            self.assertEqual(kwargs, {"assets": {"ui"}})
            try:
                self.entered.set()
                yield self.session
            finally:
                self.cleaned.set()

        self.assets = self.enterContext(patch.object(desktop, "dashboard_assets", return_value={"ui"}))
        self.enterContext(patch.object(desktop, "running", fixture))

    def test_expiry(self):
        self.session.deadline = 0
        self.runtime.thread.start()
        self.addCleanup(self.runtime.close)
        self.assertTrue(self.runtime.finished.wait(3))
        self.assertTrue(self.cleaned.is_set())
        self.assertEqual(self.runtime.result, "Pairing ended")

    def test_paired_survives_deadline_until_operator_close(self):
        self.session.deadline = 0
        self.session.paired.set()
        self.runtime.thread.start()
        self.addCleanup(self.runtime.close)
        self.assertTrue(self.entered.wait(3))
        self.assertFalse(self.runtime.finished.wait(.3))
        self.runtime.close()
        self.assertTrue(self.cleaned.is_set())
        self.assertTrue(self.session.stop.is_set())
        self.assertIsNone(self.runtime.session)

    def test_safe_start_failure(self):
        self.assets.side_effect = OSError("fixture-sensitive-path")
        self.runtime.run()
        self.assertTrue(self.runtime.finished.is_set())
        self.assertEqual(self.runtime.result, "Startup or cleanup failed")
        self.assertIsNone(self.runtime.session)
