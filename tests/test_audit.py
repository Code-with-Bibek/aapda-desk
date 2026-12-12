"""Regression tests from the December 2026 deep audit.

Each test pins a bug reproduced against the original code before the
fix: Nepali-only titles normalising to an empty dedup key, naive
timestamps crashing scoring, malformed records crashing the whole
pipeline, and unvalidated replay query parameters.
"""
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aapda  # noqa: E402
import server  # noqa: E402


def raw(**kw):
    d = {"id": 1, "title": "Flood at Kathmandu", "titleNe": "बाढी",
         "streetAddress": "Kathmandu", "hazard": 11,
         "point": {"type": "Point", "coordinates": [85.32, 27.70]},
         "incidentOn": "2026-12-10T00:00:00+05:45",
         "verified": True, "loss": 100000, "source": "nepal_police"}
    d.update(kw)
    return d


class TestNepaliPlaceKey(unittest.TestCase):
    def test_devanagari_survives_normalisation(self):
        key = aapda.normalize_place("काठमाडौंमा बाढी")
        self.assertIn("बाढी", key)
        self.assertTrue(key.strip())

    def test_latin_accents_still_stripped(self):
        self.assertEqual(aapda.normalize_place("Café Flood!"), "cafe flood")

    def test_nepali_titles_can_deduplicate(self):
        a = aapda.normalize_incident(raw(id=1, title="काठमाडौंमा बाढी"))
        b = aapda.normalize_incident(raw(id=2, title="काठमाडौंमा बाढी"))
        self.assertTrue(aapda.is_duplicate(a, b))


class TestRobustNormalise(unittest.TestCase):
    def test_naive_timestamp_read_as_nepal_time_and_scores(self):
        inc = aapda.normalize_incident(
            raw(incidentOn="2026-12-10T00:00:00", loss="500000"))
        self.assertIsNotNone(inc)
        self.assertEqual(inc["loss_npr"], 500000.0)
        cluster = {"canonical": inc, "members": [inc], "reasons": []}
        score, _ = aapda.score_cluster(
            cluster, now=datetime(2026, 12, 11, tzinfo=timezone.utc))
        self.assertTrue(0 <= score <= 100)

    def test_malformed_records_dropped_not_crashing(self):
        bad = [None, "junk", raw(point={"coordinates": ["x", 27.7]}),
               raw(point={"coordinates": [999, 999]}),
               raw(point={"coordinates": [float("nan"), 27.7]}),
               raw(point="not a dict"), raw(title=123, incidentOn=None)]
        for record in bad:
            self.assertIsNone(aapda.normalize_incident(record))

    def test_string_false_is_not_verified(self):
        inc = aapda.normalize_incident(raw(verified="false"))
        self.assertFalse(inc["verified"])


class TestGeoWindow(unittest.TestCase):
    def test_quake_window_is_exact_not_truncated_days(self):
        inc = aapda.normalize_incident(raw())
        quakes = [{"mag": 5.0, "place": "near", "lat": 27.8, "lon": 85.4,
                   "time": "2026-12-24T23:00:00+05:45"}]  # 14d 23h later
        self.assertIsNone(aapda.nearest_quake(inc, quakes, max_days=14))


class TestReplayParams(unittest.TestCase):
    def test_valid_params(self):
        self.assertEqual(server.parse_replay_params(
            {"start": ["2015-07-03"], "days": ["5"]}), ("2015-07-03", 5))

    def test_invalid_params_raise_value_error(self):
        for qs in ({"start": ["not-a-date"]}, {"start": ["2015-02-30"]},
                   {"days": ["abc"]}, {"days": ["0"]}, {"days": ["99999"]}):
            with self.assertRaises(ValueError):
                server.parse_replay_params(qs)


if __name__ == "__main__":
    unittest.main()
