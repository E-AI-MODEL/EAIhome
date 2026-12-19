"""Read-only comparison through both the Python and CLI interfaces."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from eaihome.search import compare_revisions, db_path, rebuild
from eaihome.store import add_file


class CompareTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.home = self.root / "corpus"

    def add(self, name, text, revision, *, groups=("owner",), family="toetsafspraak"):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return add_file(
            self.home, path, family=family, version=revision, groups=groups,
            source_system="fictief", source_updated_at="2026-09-01T10:00:00+02:00",
        )

    def test_conflicting_versions_via_cli_no_preferred_version(self):
        old = self.add("v1.md", "# Inhaaltoets\n\nTwee beoordelaars vereist.", "1")
        new = self.add("v2.md", "# Inhaaltoets\n\nDrie beoordelaars vereist.", "2")
        rebuild(self.home)
        before = db_path(self.home).read_bytes()
        reply = subprocess.run(
            [sys.executable, "-m", "eaihome", "--home", str(self.home),
             "compare", "toetsafspraak", "beoordelaars"],
            check=True, capture_output=True, text=True,
        )
        result = json.loads(reply.stdout)
        self.assertIsNone(result["applicable_record_id"])
        self.assertEqual(1, result["schema_version"])
        self.assertEqual(before, db_path(self.home).read_bytes())
        by_version = {r["version"]: r for r in result["revisions"]}
        for version, record, text in (
            ("1", old, "Twee beoordelaars vereist."),
            ("2", new, "Drie beoordelaars vereist."),
        ):
            row = by_version[version]
            self.assertEqual(record["record_id"], row["record_id"])
            self.assertEqual(record["sha256"], row["sha256"])
            self.assertEqual("fictief", row["source_system"])
            self.assertEqual(record["source_updated_at"], row["source_updated_at"])
            self.assertEqual({"section": "Inhaaltoets", "excerpt": text}, row["match"])

    def test_miss_and_group_filter_are_distinct(self):
        self.add("a.md", "Twee beoordelaars vereist.", "1")
        self.add("b.md", "Surveillance apart beschreven.", "2")
        self.add("c.md", "Vier beoordelaars vereist.", "3", groups=("restricted",))
        self.add("d.md", "Vijf beoordelaars vereist.", "4", family="anders")
        rebuild(self.home)
        result = compare_revisions(self.home, "toetsafspraak", "beoordelaars")
        by_version = {r["version"]: r["match"] for r in result["revisions"]}
        self.assertEqual({"1", "2"}, set(by_version))
        self.assertIsNotNone(by_version["1"])
        self.assertIsNone(by_version["2"])
        self.assertEqual([], compare_revisions(self.home, "ontbreekt", "beoordelaars")["revisions"])

    def test_same_revision_label_does_not_hide_different_records(self):
        self.add("a.md", "Twee beoordelaars vereist.", "1")
        self.add("b.md", "Drie beoordelaars vereist.", "1")
        self.add("c.md", "Drie beoordelaars vereist.", "2")
        rebuild(self.home)
        rows = compare_revisions(self.home, "toetsafspraak", "beoordelaars")["revisions"]
        self.assertEqual(3, len({r["record_id"] for r in rows}))
        self.assertEqual(2, len({r["sha256"] for r in rows}))

    def test_empty_inputs_are_refused(self):
        self.add("a.md", "Een aanwijzing.", "1")
        rebuild(self.home)
        for family, query, groups in [
            (" ", "aanwijzing", ("owner",)),
            ("toetsafspraak", "...", ("owner",)),
            ("toetsafspraak", "aanwijzing", ()),
        ]:
            with self.subTest(family=family, query=query, groups=groups):
                with self.assertRaises(ValueError):
                    compare_revisions(self.home, family, query, groups=groups)
