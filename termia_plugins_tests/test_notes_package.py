# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the Notes archive and its resources independently of GTK."""
import hashlib
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

from package_plugin import build_package

ROOT = Path(__file__).resolve().parents[1]


class NotesPackageTests(unittest.TestCase):
    def test_real_notes_package_is_reproducible_and_includes_translations_and_style(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            snapshot = work / "source.tar"
            with tarfile.open(snapshot, "w") as archive:
                archive.add(ROOT / "LICENSE", arcname="LICENSE")
                for path in sorted((ROOT / "notes").rglob("*")):
                    if path.is_file() and "__pycache__" not in path.parts:
                        archive.add(path, arcname=str(path.relative_to(ROOT)))
            first, first_sum = build_package(snapshot, "notes", work / "first")
            second, second_sum = build_package(snapshot, "notes", work / "second")
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(first_sum.read_bytes(), second_sum.read_bytes())
            digest = hashlib.sha256(first.read_bytes()).hexdigest()
            self.assertEqual(first_sum.read_text(), f"{digest}  {first.name}\n")
            with tarfile.open(first, "r:gz") as archive:
                manifest = json.load(archive.extractfile("notes/plugin.json"))
                self.assertEqual(manifest["id"], "notes")
                self.assertEqual(manifest["api_version"], 2)
                self.assertEqual(first.name, f'termia-plugin-notes-{manifest["version"]}.tar.gz')
                module = "notes/src/termia_notes"
                names = set(archive.getnames())
                self.assertTrue({
                    "notes/LICENSE",
                    f"{module}/__init__.py",
                    f"{module}/assets/termia-notes.xml",
                    *(f"{module}/locales/{language}.json" for language in ("en", "es", "ca")),
                } <= names)
