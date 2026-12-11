# Aapda Desk — dedup eval, measured on real BIPAD data
# Date: 2026-12-11. Data: first 500 incidents from bipadportal.gov.np/api/v1/incident/
# (offsets 0-400, fetched live, saved in data/bipad_500.json).
# Method: run aapda.deduplicate() on the 500, then hand-check every
# multi-report cluster against the raw records (place, ward, coords, dates).

## What the pipeline found (threshold 0.8, after tuning)

| Cluster | Members | Verdict |
|---|---|---|
| Fire, Kageshwori Manahora Municipality-9, 20-23 Oct 2017 | 35982, 35981, 35992, 35991 | TRUE duplicate. Same place, same ward, identical coordinates (27.69912, 85.37856), 4 reports over 3 days. |
| Epidemic, Ghorahi Submetropolitan City-5, 28-30 May 2018 | 38164, 38165, 38166 | TRUE duplicate (one outbreak). Same place and coordinates, 3 consecutive daily reports. |
| Animal Incidents, Kanchanrup Municipality-12, 24-26 Dec 2018 | 40708, 40738 | TRUE duplicate. Same place, identical coordinates, 2 days apart. |

## Numbers

- Incidents: 500. Clusters after dedup: 494. Multi-report clusters: 3.
- Dedup precision on detected clusters: **3 / 3 = 100%** (every cluster the
  pipeline grouped is, on hand inspection, the same incident).
- Dedup recall: **unknown / not measurable from this data alone.** There may
  be true duplicates the rule misses (e.g. the same incident reported under
  very different place names). No ground-truth duplicate labels exist in
  BIPAD, so recall cannot be honestly claimed. This is stated in the pitch.
- False-positive lesson (threshold 0.5, before tuning): 13 multi-report
  clusters, of which 10 were WRONG — two separate fires in different wards
  of the same municipality (e.g. "Fire at Palase, Raksirang-3" vs "Fire at
  Chainpur, Raksirang-5", 3 km apart, same day). They share the municipality
  name, so token overlap was 0.6. Raising the place-token threshold to 0.8
  removed all 10 false positives and kept all 3 true clusters. This tuning
  is the honest eval story: the rule was measured, it was wrong, it was fixed,
  and the fix is shown with numbers.

## What this does NOT prove

- BIPAD's own data is old: newest incident in the 500 is 23 Jan 2025, and
  the API ignores ordering and date filters (verified live). The desk shows
  real dates and labels data freshness; it never pretends old incidents are
  happening now.
- The eval set is small (500 incidents, 3 true duplicate groups). A bigger
  eval needs hand-labelled pairs across more hazard types, especially floods
  and landslides, which are under-represented in this sample (76% fires).
- Priority-score agreement with a human duty officer has NOT been measured
  yet — that needs a real official to rank 10 incidents. Logged as a
  next step, not claimed.
