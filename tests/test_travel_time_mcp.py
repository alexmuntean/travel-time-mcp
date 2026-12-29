# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=1.9,<2", "tzfpy>=1.0", "tzdata"]
# ///
"""Offline tests: uv run --script tests/test_travel_time_mcp.py"""
import asyncio
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import travel_time_mcp as t

WALK = {"mode": "WALK", "from": {"name": "START"}, "to": {"name": "Airport"}, "duration": 180, "startTime": "2027-02-18T10:32:00Z", "endTime": "2027-02-18T10:35:00Z"}
TRAIN = {"mode": "REGIONAL_RAIL", "from": {"name": "Airport", "track": "2"}, "to": {"name": "Termini"}, "duration": 1920, "startTime": "2027-02-18T10:35:00Z",
         "endTime": "2027-02-18T11:07:00Z", "routeShortName": "RV", "headsign": "Roma", "agencyName": "Trenitalia", "realTime": False, "intermediateStops": [{}, {}]}
TINY = {**WALK, "duration": 20}


class Tests(unittest.TestCase):
    def setUp(self):
        self.asked, self.answer = [], {}
        t.known.clear()

        async def fetch(url):
            self.asked.append(url)
            if "nominatim" in url:
                return [] if "nowhere" in url else [{"lat": "41.9", "lon": "12.5", "display_name": "Somewhere, Rome"}]
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer
        t.fetch = fetch

    def call(self, tool, *args, **kwargs):
        return json.loads(asyncio.run(tool(*args, **kwargs)))

    def test_coordinates(self):
        self.assertEqual(t.coordinates("41.9, 12.5"), (41.9, 12.5))
        self.assertIsNone(t.coordinates("Via 12, 5"))
        self.assertIsNone(t.coordinates("95.0,12.5"))

    def test_road(self):
        self.answer = {"routes": [{"duration": 1583, "distance": 1979}]}
        out = self.call(t.get_travel_time, "41.9,12.5", ["Trevi, Rome", "nowhere"])
        self.assertEqual((out["trips"][0]["walk"]["minutes"], out["trips"][0]["car"]["km"]), (26, 2.0))
        self.assertIn("Place not found", out["trips"][1]["error"])
        self.assertIn("error", self.call(t.get_travel_time, "41.9,12.5", ["x"], ["fly"]))

    def test_transit(self):
        self.answer = {"itineraries": [{"duration": 2100, "startTime": WALK["startTime"], "endTime": TRAIN["endTime"], "transfers": 0, "legs": [WALK, TRAIN, TINY]}], "direct": []}
        out = self.call(t.get_transit_route, "41.79,12.25", "41.9,12.5", "2027-02-18T11:30")
        sent = parse_qs(urlsplit(self.asked[-1]).query)
        self.assertEqual(sent["time"], ["2027-02-18T10:30:00Z"])
        self.assertEqual(sent["arriveBy"], ["false"])
        option = out["options"][0]
        self.assertEqual((option["departs"], option["arrives"], option["changes"], len(option["steps"])), ("2027-02-18 11:32", "2027-02-18 12:07", 0, 2))
        self.assertEqual({k: option["steps"][1][k] for k in ("line", "platform", "stops", "live")}, {"line": "RV", "platform": "2", "stops": 3, "live": False})
        self.assertEqual(option["steps"][0]["from"], "start")

    def test_transit_cancelled_and_errors(self):
        self.answer = {"itineraries": [{"duration": 1, "startTime": WALK["startTime"], "endTime": WALK["endTime"], "legs": [{**TRAIN, "cancelled": True}]}]}
        out = self.call(t.get_transit_route, "41.79,12.25", "41.9,12.5")
        self.assertEqual(out["options"], [])
        self.assertIn("note", out)
        self.assertIn("when must look like", self.call(t.get_transit_route, "41.79,12.25", "41.9,12.5", "tomorrow")["error"])
        self.answer = OSError("down")
        self.assertEqual(self.call(t.get_transit_route, "41.79,12.25", "41.9,12.5")["error"], t.BUSY)


unittest.main()
