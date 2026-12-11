import datetime as dt
import unittest

from tsl import calibrate, outliers, transcripts
from tsl.youtube_api import iso_duration_seconds


class Core(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(iso_duration_seconds("PT1H2M3S"), 3723)
        self.assertEqual(iso_duration_seconds("PT45S"), 45)

    def test_auc(self):
        self.assertEqual(calibrate.auc([3, 4], [1, 2]), 1.0)
        self.assertEqual(calibrate.auc([1], [1]), 0.5)

    def test_outlier_uses_channel_peers(self):
        now = dt.datetime(2026, 12, 11, tzinfo=dt.timezone.utc)
        rows = [{"id": str(i), "title": "t", "ch": "A", "chid": "A", "v": 100, "s": 900,
                 "d": (now - dt.timedelta(days=30 + i)).isoformat(), "file": "x"} for i in range(8)]
        rows[0]["v"] = 400
        out = {r["id"]: r for r in outliers.score(rows, now=now)}
        self.assertEqual(out["0"]["outlier"], 4.0)
        self.assertEqual(out["0"]["label"], "hit")
        self.assertEqual(out["1"]["label"], "mid")

    def test_young_videos_not_labelled(self):
        now = dt.datetime(2026, 12, 11, tzinfo=dt.timezone.utc)
        rows = [{"id": str(i), "title": "t", "ch": "A", "chid": "A", "v": 100, "s": 900,
                 "d": (now - dt.timedelta(days=2 + 3 * i)).isoformat(), "file": "x"} for i in range(10)]
        ids = {r["id"] for r in outliers.score(rows, now=now)}
        self.assertNotIn("0", ids)

    def test_garbled(self):
        self.assertTrue(transcripts.garbled("Foreign speech. for camera. hospital"))
        self.assertFalse(transcripts.garbled("ஒரே ராத்திரி 15 கிலோ தங்கம்"))


if __name__ == "__main__":
    unittest.main()
