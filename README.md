# Aapda Desk (आपदा डेस्क)

[![tests](https://github.com/Code-with-Bibek/aapda-desk/actions/workflows/tests.yml/badge.svg)](https://github.com/Code-with-Bibek/aapda-desk/actions/workflows/tests.yml)

Disaster incident triage and verified briefing desk for Nepal's district
disaster officials and NGOs. It polls public feeds, removes duplicate
reports of the same incident, and produces a bilingual briefing where
every line carries its evidence. One honesty note up front: the main
incident feed (BIPAD) is real but stale, with its newest incident from
January 2025, so this is a working triage pipeline demonstrated on real
data, not a live early warning service. See "Data honesty" below.

## What it does

1. **Polls public feeds, no keys, no cost:** BIPAD incident API, USGS
   earthquake API, NASA POWER rainfall. All three were verified reachable
   on 2026-12-11; BIPAD's incident data itself is stale (see below).
2. **Deduplicates:** same hazard + within 5 km + within 72 h + place names
   match (token overlap ≥ 0.8) = one incident, several reports.
3. **Geo-matches:** nearest USGS quake within 150 km / 14 days; NASA POWER
   rainfall for the 7 days before the incident at its location.
4. **Scores priority transparently:** weighted sum 0-100 (severity 30,
   corroboration 25, recency 20, verified 10, loss 10, rainfall 5). The
   weights and every incident's breakdown are shown in the UI. No black box.
5. **Briefs bilingually:** one-click printable briefing in English and Nepali.
   Every line carries its evidence chain (BIPAD id, USGS quake, NASA rainfall).
6. **Replay mode:** real historical incidents (3-7 July 2015 floods and
   landslides) replayed as a live stream, clearly labelled REPLAY.

No agents, no LLM. The pipeline is deterministic Python, and every
score can be traced back to the records behind it. (An LLM briefing
writer is a future optional layer, not needed for the facts.)

## Run it

```bash
git clone https://github.com/Code-with-Bibek/aapda-desk.git
cd aapda-desk
python3 server.py        # zero dependencies, Python 3.10+ standard library only
# open http://localhost:8000
```

The bundled sample data means the desk works with no network at all;
the UI labels whether what you are seeing is `live`, `cached`, or
`sample` data, and replay mode is labelled REPLAY.

Endpoints: `/api/state`, `/api/briefing?lang=en|ne`, `/api/replay`,
`/api/eval`, `POST /api/refresh`.

## Tests

```bash
python3 -m unittest discover -s tests -v
# 27 tests: normalisation, haversine, dedup (incl. real Halesi duplicates),
# scoring, geo-matching, briefing (EN + NE), plus December 2026 deep
# audit regressions. All pass.
```

## Eval (measured, honest)

- Dedup on 500 real BIPAD incidents: 494 clusters, 3 multi-report clusters,
  precision on detected clusters **3/3 = 100%**. Recall **not measurable**
  (no ground-truth labels in BIPAD). See `eval/dedup_eval.md`.
- Tuning story: place-token threshold 0.5 gave 10 false-positive clusters
  (separate fires, same municipality); 0.8 removed all 10, kept all 3 true ones.
- Priority-score agreement with a human duty officer: **not measured yet** —
  needs a real official to rank 10 incidents.

## Data honesty — read this before demoing

- **BIPAD's incident feed is real but stale.** Newest incident in our
  500-record sample is 23 Jan 2025; the API ignores ordering and date
  filters (verified live). The UI shows real dates and a freshness banner.
  Nothing is presented as happening now unless it is USGS data or the
  labelled replay.
- **USGS is live:** 3 quakes M≥4.0 in the Nepal box in the last 30 days.
- **NASA POWER is live** but lags ~2 days (values -999 for the last 2 days
  are ignored, not treated as zero).
- **No invented data.** Where live data is unavailable the server falls back
  to cache, then to the bundled sample (`data/bipad_500.json`, real BIPAD
  records), and the UI labels the origin as `live`, `cached`, or `sample`.

## Files

| File | What it is |
|---|---|
| `aapda.py` | Core pipeline: normalize, dedup, geo-match, score, briefing |
| `server.py` | Stdlib HTTP server + API + cache/fallback |
| `static/index.html` | The desk UI (queue, Leaflet map, evidence panel, briefing) |
| `tests/test_pipeline.py` | 18 pipeline unit tests |
| `tests/test_audit.py` | 9 deep audit regression tests |
| `eval/dedup_eval.md` | Measured dedup eval |
| `data/bipad_500.json` | 500 real BIPAD incidents (sample/fallback) |
| `data/replay_hazards.json` | 300 real flood/landslide/heavy-rain incidents for replay |
| `data/cache.json` | Live-fetch cache (created on first run) |
| `data/weather_cache.json` | NASA POWER rainfall cache (created on first run) |
| `DEMO_SCRIPT.md` | How to demo it to judges |

## What is NOT done yet

- Priority agreement eval with a real duty officer (needs a conversation).
- Bigger dedup eval across floods/landslides (sample is 76% fires).
- Optional LLM briefing prose (Gemini Flash free tier) — template briefing
  ships first; LLM only polishes wording, never decides facts.
- SMS alerting (design only, no live send — honestly mocked in the report).
- A scheduled refresh so the cache never silently ages.

## December 2026 deep audit fixes

A line by line audit reproduced and fixed real bugs, each pinned by a
regression test in `tests/test_audit.py`. The dedup eval is unchanged:
500 real incidents still give 494 clusters and 3 multi-report clusters.

- Nepali-only titles normalised to an empty dedup key, so they could
  never deduplicate. Devanagari text and its vowel signs now survive
  normalisation, while Latin accents are still stripped.
- A timestamp without a timezone crashed scoring for the whole desk.
  Naive timestamps are now read as Nepal time (UTC+05:45).
- One malformed record (text coordinates, coordinates off the planet,
  a string loss, a "false" verified flag) could crash or corrupt the
  pipeline. Records are now cleaned or dropped individually.
- The earthquake match window truncated to whole days, so a quake
  14 days and 23 hours away passed a 14 day window. It is exact now.
- `/api/replay` crashed on bad query parameters; it now returns a
  clean 400. Replay incidents also show their real verified status
  instead of always claiming verified, and a failed NASA rainfall
  lookup is no longer cached forever.
- API values interpolated into the page are now all HTML-escaped,
  including numeric fields, so a hostile feed value cannot inject
  markup into the desk UI.

## Licence

MIT. See LICENSE.
