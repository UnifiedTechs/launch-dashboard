import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import server
import settings


class PanelHealthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.owner = settings.Settings(root)
        self.board = server.Board(root, owner=self.owner)
        self.board.launch.data = dict(sites=self.owner.options["sites"], at=10000, value=[])

    def test_stale_matches_display_deadline(self):
        end = 10000 + server.lifetime([], 10000)
        for now, expected in [(end-1, False), (end, True)]:
            with patch("server.time.time", return_value=now):
                self.assertEqual(self.owner.health()["stale"], expected)

    def test_new_sites_do_not_inherit_schedule_age(self):
        self.owner.options = dict(self.owner.options, sites="11")
        h = self.owner.health()
        self.assertIsNone(h["last"])
        self.assertIsNone(h["age"])
        self.assertFalse(h["stale"])

    def test_health_without_schedule(self):
        self.board.launch.data = None
        with patch.object(self.board.launch, "get", side_effect=AssertionError("unexpected request")):
            self.assertFalse(self.owner.health()["stale"])
