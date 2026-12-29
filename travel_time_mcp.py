# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=1.9,<2", "tzfpy>=1.0", "tzdata"]
# ///
"""MCP server with two tools: travel time on foot, by car and by bike, and public transport routes with lines, stops and times.

No keys or accounts. Places and streets come from OpenStreetMap (Nominatim and the FOSSGIS routing servers), timetables
from Transitous. These are free community services: keep the use light and read their rules, linked in the README.
"""
import asyncio
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from mcp.server.fastmcp import FastMCP
from tzfpy import get_tz

VERSION = "0.1.1"
AGENT = {"User-Agent": f"travel-time-mcp/{VERSION} (+https://github.com/alexmuntean/travel-time-mcp)"}
GEOCODER = "https://nominatim.openstreetmap.org/search?"
ROADS = "https://routing.openstreetmap.de/routed-{profile}/route/v1/driving/{lon1},{lat1};{lon2},{lat2}?overview=false"
TRANSIT = "https://api.transitous.org/api/v5/plan?"
MODES = {"walk": ("foot", "walking"), "car": ("car", "driving"), "bike": ("bike", "bicycling")}
SOURCES = "OpenStreetMap contributors (https://www.openstreetmap.org/copyright)"
TIMETABLES = "Transitous (https://transitous.org/sources/)"
SECONDS = 40
WALK_SECONDS = 1500  # to the first stop and from the last one
BUSY = "The map service did not answer. Try again."

mcp = FastMCP("travel-time")
known, last, gates = {}, {}, {}


async def fetch(url):
    """One request a second to each service."""
    host = urllib.parse.urlsplit(url).netloc

    def read():
        with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=SECONDS) as reply:
            return json.load(reply)

    async with gates.setdefault(host, asyncio.Lock()):
        await asyncio.sleep(max(0, last.get(host, 0) + 1.1 - time.monotonic()))
        try:
            return await asyncio.to_thread(read)
        finally:
            last[host] = time.monotonic()


def coordinates(text):
    pair = re.fullmatch(r"(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)", text)
    if pair and abs(float(pair[1])) <= 90 and abs(float(pair[2])) <= 180:
        return float(pair[1]), float(pair[2])
    return None


async def place(text):
    """(latitude, longitude, full name)"""
    text = " ".join(str(text).split())[:160]
    given = coordinates(text)
    if given:
        return *given, text
    if text not in known:
        hits = await fetch(GEOCODER + urllib.parse.urlencode({"q": text, "format": "jsonv2", "limit": 1}))
        if not hits:
            raise LookupError(f"Place not found: {text}. Add the city, write the street address, or give latitude,longitude.")
        known[text] = (float(hits[0]["lat"]), float(hits[0]["lon"]), hits[0]["display_name"])
    return known[text]


def reason(exc):
    return str(exc) if isinstance(exc, (LookupError, ValueError)) and not isinstance(exc, json.JSONDecodeError) else BUSY


def maps_link(start, end, mode):
    query = {"api": 1, "origin": f"{start[0]},{start[1]}", "destination": f"{end[0]},{end[1]}", "travelmode": mode}
    return "https://www.google.com/maps/dir/?" + urllib.parse.urlencode(query, safe=",")


async def road(start, end, mode):
    profile, link_mode = MODES[mode]
    link = maps_link(start, end, link_mode)
    try:
        data = await fetch(ROADS.format(profile=profile, lat1=start[0], lon1=start[1], lat2=end[0], lon2=end[1]))
        route = data["routes"][0]
    except Exception:
        return {"error": "No route, or the map service did not answer.", "maps_link": link}
    return {"minutes": max(1, round(route["duration"] / 60)), "km": round(route["distance"] / 1000, 1), "maps_link": link}


@mcp.tool()
async def get_travel_time(origin: str, destinations: list[str], modes: list[str] = ["walk", "car"]) -> str:
    """How long it takes and how far it is from one place to others, on foot, by car or by bike. modes: walk, car, bike. For bus, metro and train use get_transit_route.

    origin and each destination (1-10): a name with its city ("Colosseum, Rome"), a street address, or "latitude,longitude". Check in "found_as" that the
    right place was used. Walking is for an adult without stops; car time is without traffic or parking.
    """
    if not modes or any(m not in MODES for m in modes) or not 1 <= len(destinations) <= 10:
        return json.dumps({"error": "modes are walk, car or bike, with 1-10 destinations."})
    try:
        start = await place(origin)
    except Exception as exc:
        return json.dumps({"error": reason(exc)}, ensure_ascii=False)
    trips = []
    for wanted in destinations:
        try:
            end = await place(wanted)
        except Exception as exc:
            trips.append({"to": wanted, "error": reason(exc)})
            continue
        trips.append({"to": wanted, "found_as": end[2], **{m: await road(start, end, m) for m in dict.fromkeys(modes)}})
    return json.dumps({"from": origin, "found_as": start[2], "trips": trips, "source": SOURCES}, ensure_ascii=False)


def zone(spot):
    return ZoneInfo(get_tz(spot[1], spot[0]) or "UTC")


def local(stamp, tz):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(tz).strftime("%Y-%m-%d %H:%M")


def step(leg, tz):
    stops = [leg[side].get("name") for side in ("from", "to")]
    stops = [{"START": "start", "END": "destination"}.get(name, name) for name in stops]
    out = {"by": leg["mode"].lower(), "from": stops[0], "to": stops[1], "minutes": round(leg.get("duration", 0) / 60)}
    if leg["mode"] == "WALK":
        return out
    out |= {"line": leg.get("displayName") or leg.get("routeShortName") or leg.get("routeLongName"), "direction": leg.get("headsign"), "operator": leg.get("agencyName"),
            "departs": local(leg["startTime"], tz), "arrives": local(leg["endTime"], tz), "stops": len(leg.get("intermediateStops") or []) + 1,
            "platform": leg["from"].get("track"), "live": bool(leg.get("realTime")),
            "notices": [a.get("headerText") for a in leg.get("alerts") or [] if a.get("headerText")][:3]}
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def trip(itinerary, tz):
    steps = [step(leg, tz) for leg in itinerary["legs"] if leg["mode"] != "WALK" or leg.get("duration", 0) >= 60]
    return {"minutes": round(itinerary["duration"] / 60), "departs": local(itinerary["startTime"], tz), "arrives": local(itinerary["endTime"], tz),
            "changes": itinerary.get("transfers", 0), "steps": steps}


def nearer(moment, now):
    """The same weekday and hour 7 to 13 days from now, or None when the wanted day is not after that."""
    weeks = (moment - now).days // 7 - 1
    return moment - timedelta(weeks=weeks) if weeks > 0 else None


async def connections(start, end, moment, arrive_by, count):
    query = {"fromPlace": f"{start[0]},{start[1]}", "toPlace": f"{end[0]},{end[1]}", "time": moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "arriveBy": str(arrive_by).lower(), "numItineraries": count, "maxPreTransitTime": WALK_SECONDS, "maxPostTransitTime": WALK_SECONDS}
    data = await fetch(TRANSIT + urllib.parse.urlencode(query))
    running = [i for i in data.get("itineraries", []) if not any(leg.get("cancelled") for leg in i["legs"])]
    return running[-count:] if arrive_by else running[:count], data.get("direct") or []


@mcp.tool()
async def get_transit_route(origin: str, destination: str, when: str = "", arrive_by: bool = False, options: int = 3) -> str:
    """Public transport from one place to another: bus, metro, tram, train, ferry, with lines, stops, changes and times. Also long trips between cities or countries.

    Places as in get_travel_time. when: local time at the origin, "2027-02-18T11:35"; empty means now. arrive_by: when is the latest arrival. options 1-5.
    Times are local at the origin and come from published timetables; "live" marks real-time data. No ticket prices, and some operators are missing, so no result
    does not prove that there is no connection. City timetables often reach only a few weeks ahead: then the answer has "timetable_of", another day it was taken
    from, and you must say so. On such a day a long trip may end with a long walk; ask for the last part (station to address) on its own. For an airport or a big place name its station or terminal. Check the operator before buying or travelling.
    """
    try:
        start, end = await place(origin), await place(destination)
        tz = zone(start)
        moment = datetime.now(timezone.utc)
        if when.strip():
            try:
                moment = datetime.fromisoformat(when.strip())
            except ValueError:
                raise ValueError('when must look like 2027-02-18T11:35.') from None
            moment = moment if moment.tzinfo else moment.replace(tzinfo=tz)
        count = min(5, max(1, options))
        found, direct = await connections(start, end, moment, arrive_by, count)
        shown = None
        other = None if found else nearer(moment, datetime.now(timezone.utc))
        if other:
            found, direct = await connections(start, end, other, arrive_by, count)
            shown = other.astimezone(tz).strftime("%Y-%m-%d") if found else None
        trips = [trip(i, tz) for i in found]
    except Exception as exc:
        return json.dumps({"error": reason(exc)}, ensure_ascii=False)
    out = {"from": start[2], "to": end[2], "times_in": str(tz), "options": trips, "maps_link": maps_link(start, end, "transit"), "source": f"{TIMETABLES}, {SOURCES}"}
    if shown:
        out |= {"timetable_of": shown, "note": f"No timetable is published yet for the day you asked. This is the same weekday on {shown}: lines and durations are a guide, look again closer to the trip."}
    if not trips:
        out["note"] = "No connection found in the timetables for this time. Try another time, or look at the operator's site."
    walks = [round(d["duration"] / 60) for d in direct if all(leg["mode"] == "WALK" for leg in d["legs"])]
    if walks:
        out["on_foot_minutes"] = min(walks)
    return json.dumps(out, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()
