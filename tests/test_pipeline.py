"""Tests for the Aapda Desk core pipeline. Run: python3 -m unittest discover -s tests -v"""
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import aapda


def raw_incident(**kw):
    d = {
        "id": 1, "title": "Flood at Halesi Tuwachung Municipality-11",
        "titleNe": "बाढी", "streetAddress": "Halesi Tuwachung Municipality-11",
        "hazard": 11, "point": {"type": "Point", "coordinates": [86.6, 27.2]},
        "incidentOn": "2015-07-03T00:00:00+05:45", "reportedOn": "2015-07-03T10:00:00+05:45",
        "verified": True, "loss": 100000, "source": "nepal_police", "dataSourceId": 1,
    }
    d.update(kw)
    return d


class TestNormalize(unittest.TestCase):
    def test_place_key(self):
        self.assertEqual(aapda.normalize_place("Halesi Tuwachung Municipality-11"),
                         "halesi tuwachung municipality 11")

    def test_haversine_kathmandu_pokhara(self):
        # Kathmandu (27.70, 85.32) to Pokhara (28.21, 83.99): about 147 km
        d = aapda.haversine_km(27.70, 85.32, 28.21, 83.99)
        self.assertTrue(130 < d < 165, d)

    def test_hazard_known(self):
        self.assertEqual(aapda.hazard_info(11)[0], "Flood")
        self.assertEqual(aapda.hazard_info(11)[1], "बाढी")
        self.assertEqual(aapda.hazard_info(11)[2], 5)

    def test_normalize_drops_bad_record(self):
        self.assertIsNone(aapda.normalize_incident({"id": 9, "title": "x"}))
        inc = aapda.normalize_incident(raw_incident())
        self.assertEqual(inc["hazard_en"], "Flood")
        self.assertEqual(inc["lat"], 27.2)


class TestDedup(unittest.TestCase):
    def test_real_halesi_duplicates(self):
        # Real BIPAD records, fetched live 2026-12-11: two flood reports,
        # Halesi Tuwachung, 3-4 July 2015, same area.
        a = aapda.normalize_incident(raw_incident(
            id=101, title="Flood at Tapkhola, Halesi Tuwachung Municipality-11",
            streetAddress="Tapkhola", incidentOn="2015-07-04T00:00:00+05:45",
            point={"type": "Point", "coordinates": [86.61, 27.21]}))
        b = aapda.normalize_incident(raw_incident(
            id=102, title="Flood at Halesi Tuwachung Municipality-11",
            incidentOn="2015-07-03T00:00:00+05:45"))
        self.assertTrue(aapda.is_duplicate(a, b))

    def test_different_hazard_not_duplicate(self):
        a = aapda.normalize_incident(raw_incident())
        b = aapda.normalize_incident(raw_incident(id=2, hazard=10,
                                                  title="Fire at Halesi Tuwachung Municipality-11"))
        self.assertFalse(aapda.is_duplicate(a, b))

    def test_far_apart_not_duplicate(self):
        a = aapda.normalize_incident(raw_incident())
        b = aapda.normalize_incident(raw_incident(
            id=2, point={"type": "Point", "coordinates": [88.0, 26.0]}))
        self.assertFalse(aapda.is_duplicate(a, b))

    def test_old_report_not_duplicate(self):
        a = aapda.normalize_incident(raw_incident())
        b = aapda.normalize_incident(raw_incident(
            id=2, incidentOn="2015-08-15T00:00:00+05:45"))
        self.assertFalse(aapda.is_duplicate(a, b))

    def test_deduplicate_groups(self):
        incs = [
            aapda.normalize_incident(raw_incident(id=1)),
            aapda.normalize_incident(raw_incident(
                id=2, title="Flood at Tapkhola, Halesi Tuwachung Municipality-11",
                streetAddress="Tapkhola", incidentOn="2015-07-04T00:00:00+05:45",
                point={"type": "Point", "coordinates": [86.61, 27.21]})),
            aapda.normalize_incident(raw_incident(
                id=3, title="Fire at Bhojpur Municipality-11", hazard=10,
                streetAddress="Bhojpur", incidentOn="2025-01-23T00:00:00+05:45",
                point={"type": "Point", "coordinates": [87.09, 27.16]})),
        ]
        clusters = aapda.deduplicate(incs)
        self.assertEqual(len(clusters), 2)
        flood = [c for c in clusters if c["canonical"]["hazard_en"] == "Flood"][0]
        self.assertEqual(len(flood["members"]), 2)
        self.assertTrue(flood["reasons"])


class TestScoring(unittest.TestCase):
    def _cluster(self, n_members=1, hazard=11, verified=True, loss=600000,
                 date="2026-12-10T00:00:00+05:45"):
        canon = aapda.normalize_incident(raw_incident(
            hazard=hazard, verified=verified, loss=loss, incidentOn=date))
        members = [canon] * n_members
        return {"canonical": canon, "members": members, "reasons": []}

    def test_score_breakdown_sums(self):
        now = datetime(2026, 12, 11, tzinfo=timezone.utc)
        c = self._cluster(n_members=3)
        score, bd = aapda.score_cluster(c, rainfall_mm_7d=60, now=now)
        self.assertAlmostEqual(score, sum(bd.values()), places=1)
        self.assertTrue(0 <= score <= 100)

    def test_corroboration_raises_score(self):
        now = datetime(2026, 12, 11, tzinfo=timezone.utc)
        s1, _ = aapda.score_cluster(self._cluster(1), now=now)
        s3, _ = aapda.score_cluster(self._cluster(3), now=now)
        self.assertGreater(s3, s1)

    def test_severity_ordering(self):
        now = datetime(2026, 12, 11, tzinfo=timezone.utc)
        s_flood, _ = aapda.score_cluster(self._cluster(1, hazard=11), now=now)
        s_snake, _ = aapda.score_cluster(self._cluster(1, hazard=20), now=now)
        self.assertGreater(s_flood, s_snake)

    def test_old_incident_loses_recency(self):
        now = datetime(2026, 12, 11, tzinfo=timezone.utc)
        s_new, _ = aapda.score_cluster(self._cluster(1, date="2026-12-10T00:00:00+05:45"), now=now)
        s_old, _ = aapda.score_cluster(self._cluster(1, date="2015-07-03T00:00:00+05:45"), now=now)
        self.assertGreater(s_new, s_old)

    def test_bands(self):
        self.assertEqual(aapda.priority_band(80), "HIGH")
        self.assertEqual(aapda.priority_band(50), "MEDIUM")
        self.assertEqual(aapda.priority_band(20), "LOW")


class TestGeoMatch(unittest.TestCase):
    def test_nearest_quake(self):
        inc = aapda.normalize_incident(raw_incident())
        quakes = [
            {"mag": 5.3, "place": "69 km WNW of Mangan, India",
             "lat": 27.5, "lon": 88.0, "time": "2015-07-03T05:00:00+00:00"},
            {"mag": 4.1, "place": "far away", "lat": 30.0, "lon": 80.0,
             "time": "2015-07-03T05:00:00+00:00"},
        ]
        hit = aapda.nearest_quake(inc, quakes)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["quake"]["mag"], 5.3)

    def test_no_quake_far_away(self):
        inc = aapda.normalize_incident(raw_incident())
        quakes = [{"mag": 6.0, "place": "far", "lat": 10.0, "lon": 10.0,
                   "time": "2015-07-03T05:00:00+00:00"}]
        self.assertIsNone(aapda.nearest_quake(inc, quakes))


class TestBriefing(unittest.TestCase):
    def test_briefing_has_evidence_every_line(self):
        now = datetime(2026, 12, 11, tzinfo=timezone.utc)
        canon = aapda.normalize_incident(raw_incident())
        cluster = {"canonical": canon, "members": [canon, canon], "reasons": ["x"],
                   "score": 65.0, "band": "MEDIUM",
                   "breakdown": {"severity": 30, "corroboration": 13, "recency": 5,
                                 "verified": 10, "loss": 6, "rainfall": 1}}
        b = aapda.build_briefing([cluster], [], {0: 12.5}, lang="en", now=now,
                                 generated_from="live test")
        self.assertEqual(len(b["lines"]), 1)
        line = b["lines"][0]
        self.assertTrue(line["evidence"])
        self.assertIn("BIPAD incident #1", line["evidence"][0])
        self.assertIn("NASA POWER", " ".join(line["evidence"]))

    def test_nepali_briefing(self):
        now = datetime(2026, 12, 11, tzinfo=timezone.utc)
        canon = aapda.normalize_incident(raw_incident())
        cluster = {"canonical": canon, "members": [canon], "reasons": [],
                   "score": 40.0, "band": "LOW",
                   "breakdown": {"severity": 30, "corroboration": 0, "recency": 0,
                                 "verified": 10, "loss": 0, "rainfall": 0}}
        b = aapda.build_briefing([cluster], [], {}, lang="ne", now=now)
        self.assertIn("आपदा डेस्क", b["header"])
        self.assertEqual(b["lines"][0]["hazard_ne"], "बाढी")


if __name__ == "__main__":
    unittest.main()
