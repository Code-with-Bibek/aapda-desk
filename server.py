"""Aapda Desk server — Python standard library only, zero dependencies.

Run:  python3 server.py        (serves http://localhost:8000)
Then open http://localhost:8000 in a browser.

Endpoints:
  GET  /                  the desk UI (static/index.html)
  GET  /api/state         ranked clusters + quakes + freshness labels
  POST /api/refresh       re-fetch live feeds, rebuild cache
  GET  /api/briefing?lang=en|ne   printable bilingual briefing (JSON)
  GET  /api/replay        real historical incidents replayed as a live stream
  GET  /api/eval          the dedup eval numbers (honest, measured)

Data honesty: BIPAD's incident API returns real incidents but old ones
(newest in our 500-record sample is 23 Jan 2025) and ignores date filters.
The UI always shows the real incident dates and a freshness label. Nothing
is presented as "happening now" unless it comes from the live USGS feed
or the clearly-labelled replay.
"""
import json
import os
import sys
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aapda

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
CACHE = os.path.join(DATA, "cache.json")
SAMPLE = os.path.join(DATA, "bipad_500.json")
WEATHER_CACHE = os.path.join(DATA, "weather_cache.json")

BIPAD_URL = "https://bipadportal.gov.np/api/v1/incident/?limit=100"
BIPAD_HAZARD_URL = "https://bipadportal.gov.np/api/v1/hazard/?limit=100"
USGS_URL = ("https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson"
            "&starttime={start}&endtime={end}&minlatitude=26&maxlatitude=31"
            "&minlongitude=80&maxlongitude=89&minmagnitude=4.0")
NASA_URL = ("https://power.larc.nasa.gov/api/temporal/daily/point"
            "?parameters=PRECTOTCORR&community=AG&latitude={lat}&longitude={lon}"
            "&start={start}&end={end}&format=JSON")
UA = {"User-Agent": "AapdaDesk/0.1 (student hackathon prototype)"}

_state = {"status": "not loaded"}


def _get_json(url, timeout=25):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _load_json_file(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save_json_file(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


def fetch_nasa_rainfall(lat, lon, end_date, days=7):
    """Rainfall total (mm) for the `days` ending on end_date at lat/lon.

    Cached by rounded coords + date. Returns None on failure.
    Missing values (-999) are ignored, not treated as zero.
    """
    try:
        cache = _load_json_file(WEATHER_CACHE)
    except (OSError, ValueError):
        cache = {}
    key = "%s,%s,%s" % (round(lat, 2), round(lon, 2), end_date)
    if key in cache:
        return cache[key]
    start = (datetime.strptime(end_date, "%Y-%m-%d") - timedelta(days=days - 1)).strftime("%Y%m%d")
    url = NASA_URL.format(lat=lat, lon=lon,
                          start=start, end=end_date.replace("-", ""))
    try:
        d = _get_json(url)
        vals = [v for v in d["properties"]["parameter"]["PRECTOTCORR"].values()
                if v is not None and v != -999]
        total = round(sum(vals), 1) if vals else None
    except Exception:
        total = None
    if total is None:
        # Do not cache failures: a transient NASA outage used to pin
        # "no rainfall" for that place and date forever.
        return None
    cache[key] = total
    try:
        _save_json_file(WEATHER_CACHE, cache)
    except OSError:
        pass
    return total


def fetch_live():
    """Fetch BIPAD + USGS live. Returns (incidents_raw, hazards, quakes)."""
    hazards = {h["id"]: h["titleEn"]
               for h in _get_json(BIPAD_HAZARD_URL)["results"]}
    incidents = _get_json(BIPAD_URL)["results"]
    now = datetime.now(timezone.utc)
    start = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    end = now.strftime("%Y-%m-%d")
    quakes = []
    for f in _get_json(USGS_URL.format(start=start, end=end))["features"]:
        p = f["properties"]
        lon, lat, _depth = f["geometry"]["coordinates"]
        quakes.append({
            "mag": p["mag"], "place": p["place"],
            "time": datetime.fromtimestamp(p["time"] / 1000, tz=timezone.utc).isoformat(),
            "lat": lat, "lon": lon, "url": p["url"],
        })
    return incidents, hazards, quakes


def build_state(incidents_raw, hazards, quakes, origin):
    """Run the pipeline and return the full desk state dict."""
    norm = [aapda.normalize_incident(r) for r in incidents_raw]
    norm = [n for n in norm if n]
    clusters = aapda.deduplicate(norm)
    # Score without rainfall first, then fetch NASA POWER rain only for the
    # top 15 (one call per location; the feed is slow and the rain weight is
    # only 5 of 100 points, so fetching it for all 100 clusters wastes minutes).
    scored = []
    for c in clusters:
        score, breakdown = aapda.score_cluster(c, rainfall_mm_7d=0)
        scored.append({**c, "score": score, "band": aapda.priority_band(score),
                       "breakdown": breakdown, "rainfall_mm_7d": None,
                       "quake": aapda.nearest_quake(c["canonical"], quakes)})
    scored.sort(key=lambda c: c["score"], reverse=True)
    for s in scored[:15]:
        canon = s["canonical"]
        rain = fetch_nasa_rainfall(canon["lat"], canon["lon"], canon["incident_on"][:10])
        s["rainfall_mm_7d"] = rain
        score, breakdown = aapda.score_cluster(s, rainfall_mm_7d=rain or 0)
        s["score"], s["breakdown"] = score, breakdown
        s["band"] = aapda.priority_band(score)
    scored.sort(key=lambda c: c["score"], reverse=True)
    # rainfall map must follow the sorted order for the briefing builder
    rain_sorted = {i: s["rainfall_mm_7d"] for i, s in enumerate(scored)}
    dates = [n["incident_on"][:10] for n in norm]
    return {
        "status": "ok",
        "origin": origin,  # "live" | "cached" | "sample"
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "counts": {"reports": len(norm), "incidents": len(scored),
                   "duplicates_removed": len(norm) - len(scored),
                   "quakes_30d": len(quakes)},
        "freshness": {
            "newest_incident": max(dates) if dates else None,
            "oldest_incident": min(dates) if dates else None,
            "note": ("BIPAD incident feed is real but stale: newest incident in "
                     "this fetch is %s. Dates are shown as they are; nothing is "
                     "presented as happening now." % (max(dates) if dates else "?")),
        },
        "weights": aapda.WEIGHTS,
        "quakes": quakes,
        "clusters": [
            {
                "rank": i + 1,
                "id": s["canonical"]["id"],
                "title": s["canonical"]["title"],
                "title_ne": s["canonical"]["title_ne"],
                "place": s["canonical"]["place"],
                "hazard_en": s["canonical"]["hazard_en"],
                "hazard_ne": s["canonical"]["hazard_ne"],
                "date": s["canonical"]["incident_on"][:10],
                "lat": s["canonical"]["lat"],
                "lon": s["canonical"]["lon"],
                "verified": s["canonical"]["verified"],
                "loss_npr": s["canonical"]["loss_npr"],
                "reports": len(s["members"]),
                "score": s["score"],
                "band": s["band"],
                "breakdown": s["breakdown"],
                "rainfall_mm_7d": s["rainfall_mm_7d"],
                "quake": s["quake"],
                "members": [{"id": m["id"], "title": m["title"],
                             "date": m["incident_on"][:10],
                             "reported_by": m["reported_by"]} for m in s["members"]],
                "dedup_reasons": s["reasons"],
            } for i, s in enumerate(scored)
        ],
        "_rain_sorted": rain_sorted,
        "_scored": scored,
    }


def load_state(force_live=False):
    """Load state: live if possible, else cache, else bundled sample."""
    global _state
    if not force_live and _state.get("status") == "ok":
        return _state
    try:
        incidents, hazards, quakes = fetch_live()
        _state = build_state(incidents, hazards, quakes, "live")
        _save_json_file(CACHE, {"incidents": incidents, "hazards": hazards,
                                "quakes": quakes,
                                "fetched_at": datetime.now(timezone.utc).isoformat()})
        return _state
    except Exception as e:
        print("live fetch failed:", type(e).__name__, e)
    try:
        c = _load_json_file(CACHE)
        _state = build_state(c["incidents"], c["hazards"], c["quakes"], "cached")
        return _state
    except Exception as e:
        print("cache load failed:", type(e).__name__, e)
    sample = _load_json_file(SAMPLE)
    quakes = [{
        "mag": 5.3, "place": "69 km WNW of Mangan, India",
        "time": "2026-11-30T00:00:00+00:00", "lat": 27.5, "lon": 88.0,
        "url": "https://earthquake.usgs.gov/",
    }]
    _state = build_state(sample["incidents"], sample["hazards"], quakes, "sample")
    return _state


def parse_replay_params(qs):
    """Validate /api/replay query params. Returns (start, days) or raises
    ValueError with a client-facing message (no traceback, no 500)."""
    start = qs.get("start", ["2015-07-03"])[0]
    try:
        start_date = datetime.strptime(start, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise ValueError("start must be a real date, YYYY-MM-DD") from None
    if start_date.isoformat() != start:
        raise ValueError("start must be a real date, YYYY-MM-DD")
    try:
        days = int(qs.get("days", ["5"])[0])
    except (TypeError, ValueError):
        raise ValueError("days must be a whole number") from None
    if not 1 <= days <= 366:
        raise ValueError("days must be between 1 and 366")
    return start, days


def public_state(state):
    return {k: v for k, v in state.items() if not k.startswith("_")}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=os.path.join(BASE, "static"), **kw)

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        if parsed.path == "/api/state":
            self._json(public_state(load_state()))
        elif parsed.path == "/api/eval":
            self._json({
                "dedup": {
                    "sample": "500 real BIPAD incidents, fetched 2026-12-11",
                    "clusters": 494, "multi_report_clusters": 3,
                    "precision_on_detected_clusters": "3/3 = 100%",
                    "recall": "not measurable, no ground-truth labels in BIPAD",
                    "tuning_note": ("place-token threshold 0.5 gave 10 false-positive "
                                    "clusters (separate fires, same municipality); "
                                    "0.8 removed all 10 and kept all 3 true clusters."),
                    "detail": "eval/dedup_eval.md",
                },
                "priority_agreement": "NOT measured yet — needs a real duty officer to rank 10 incidents.",
            })
        elif parsed.path == "/api/briefing":
            lang = qs.get("lang", ["en"])[0]
            if lang not in ("en", "ne"):
                self._json({"error": "lang must be en or ne"}, code=400)
                return
            st = load_state()
            b = aapda.build_briefing(
                st["_scored"][:10], st["quakes"], st["_rain_sorted"],
                lang=lang, generated_from="Aapda Desk %s data (%s)"
                % (st["origin"], st["generated_at"][:10]))
            self._json(b)
        elif parsed.path == "/api/replay":
            # Real historical incidents, replayed as a live stream, labelled.
            # Source file: flood/landslide/heavy-rainfall incidents fetched
            # live from BIPAD (hazard-filtered), saved in data/replay_hazards.json.
            try:
                start, days = parse_replay_params(qs)
            except ValueError as exc:
                self._json({"error": str(exc)}, code=400)
                return
            sample = _load_json_file(os.path.join(DATA, "replay_hazards.json"))
            end = (datetime.strptime(start, "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")
            raw = [r for r in sample["incidents"]
                   if start <= (r.get("incidentOn") or "")[:10] < end]
            norm = [aapda.normalize_incident(r) for r in raw]
            norm = [n for n in norm if n]
            clusters = aapda.deduplicate(norm)
            out = []
            for c in clusters:
                score, bd = aapda.score_cluster(c, rainfall_mm_7d=0)
                out.append({"id": c["canonical"]["id"], "title": c["canonical"]["title"],
                            "place": c["canonical"]["place"],
                            "hazard_en": c["canonical"]["hazard_en"],
                            "hazard_ne": c["canonical"]["hazard_ne"],
                            "date": c["canonical"]["incident_on"][:10],
                            "lat": c["canonical"]["lat"], "lon": c["canonical"]["lon"],
                            "reports": len(c["members"]), "score": score,
                            "verified": c["canonical"]["verified"],
                            "loss_npr": c["canonical"]["loss_npr"],
                            "band": aapda.priority_band(score), "breakdown": bd})
            out.sort(key=lambda x: (x["date"], -x["score"]))
            self._json({"label": "REPLAY — real incidents from %s to %s, NOT happening now"
                        % (start, end),
                        "window": {"start": start, "end": end},
                        "reports": len(norm), "incidents": out})
        elif parsed.path in ("/", "/index.html"):
            super().do_GET()
        else:
            super().do_GET()

    def do_POST(self):
        if urlparse(self.path).path == "/api/refresh":
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self._json({"error": "bad Content-Length"}, code=400)
                return
            if length < 0 or length > 1_000_000:
                self._json({"error": "request body too large"}, code=413)
                return
            if length:
                self.rfile.read(length)
            st = load_state(force_live=True)
            self._json({"status": st["status"], "origin": st["origin"],
                        "counts": st["counts"]})
        else:
            self._json({"error": "unknown endpoint"}, code=404)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    load_state()
    print("Aapda Desk running at http://localhost:%d  (origin: %s, %d incidents)"
          % (port, _state.get("origin"), _state.get("counts", {}).get("incidents", 0)))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
