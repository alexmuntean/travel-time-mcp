# travel-time-mcp

A small [MCP](https://modelcontextprotocol.io) server that tells an assistant how long it takes to get from one place to another:

- **`get_travel_time`**: minutes and kilometres on foot, by car and by bike, from one place to up to ten others.
- **`get_transit_route`**: bus, metro, tram, train and ferry routes with lines, stops, changes, platforms and times, in a city or across countries.

Places can be names ("Colosseum, Rome"), street addresses or `latitude,longitude`. No API key and no account.

## Use it

You need [uv](https://docs.astral.sh/uv/). It installs the few Python packages by itself.

```json
{
  "mcpServers": {
    "travel-time": {
      "command": "uv",
      "args": ["run", "--script", "/path/to/travel_time_mcp.py"]
    }
  }
}
```

## What it does not know

- Car times are without traffic or parking. Walking times are for an adult without stops.
- Transit times come from published timetables. Some operators are missing, there are no ticket prices, and dates far ahead can still change.
- City timetables are often published only a few weeks ahead. For a later day the server looks at the same weekday 7 to 13 days from now and says so (`timetable_of`).
- Place names are matched by a search, so the answer always says which place was used (`found_as`, or `from` and `to`).

## The services behind it

They are run by volunteers and non-profits. The server sends at most one request a second to each, one at a time, and names itself in every request.

| Service | Used for | Rules |
|---|---|---|
| [Nominatim](https://nominatim.org) | finding places | [usage policy](https://operations.osmfoundation.org/policies/nominatim/) |
| [FOSSGIS routing](https://routing.openstreetmap.de) | walking, car, bike | [about](https://routing.openstreetmap.de/about.html) |
| [Transitous](https://transitous.org) | public transport | [API policy](https://transitous.org/api/), [data sources](https://transitous.org/sources/) |

Keep it light and non-commercial. If you change the code or run it for many people, put your own name and contact in `AGENT`, or run your own copy of these services.

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Each answer names its sources; keep them visible when you show the results to others.

## Tests

```sh
uv run --script tests/test_travel_time_mcp.py
```

They run offline.

## Licence

[MIT](LICENSE)
