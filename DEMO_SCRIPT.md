# Aapda Desk — Demo Script (for judges, 2 minutes)

## Setup (before the demo)
1. `cd ~/workspace/hackathon-mission/aapda-desk && python3 server.py`
2. Open http://localhost:8000. Check the top banner: it says the data origin
   (`live`, `cached`, or `sample`) and the newest incident date. If the venue
   Wi-Fi is dead, the cached/sample fallback loads automatically — say so out loud.
3. Have the briefing buttons ready. Have the replay button ready.

## 30-second pitch
"When disaster hits Nepal, reports arrive faster than anyone can read them.
Aapda Desk reads them all, throws out the duplicates, checks each one against
earthquake and rainfall data, and hands the duty officer a verified briefing
in under a minute. Every line shows its evidence."

## The demo (about 90 seconds)
1. **The raw problem (10s):** "BIPAD's feed is 100 reports. Look at the top
   of the queue — 100 reports became 98 incidents. Two duplicates are already gone."
2. **The wow moment (40s):** Click **"Replay: 3–7 July 2015 floods"**.
   "These are real incidents from July 2015, replayed — labelled replay, not
   live. Nine reports arrive. Watch the Halesi flood: four separate reports,
   same place, same days — the desk merges them into ONE incident and its
   score jumps to 68 because four independent reports corroborate it."
   Click the Halesi incident. Open the evidence panel: show the dedup reason,
   the score breakdown (severity 30, corroboration 21, ...), and the NASA
   rainfall line.
3. **The briefing (30s):** Click **"Briefing (English)"**, then **"विवरण
   (नेपाली)"**. "One click, printable, in Nepali and English. Every line
   carries its evidence — BIPAD id, USGS quake, NASA rainfall. The desk
   recommends; a human decides."
4. **The number (10s):** "Dedup precision on 500 real BIPAD incidents: 3 out
   of 3 detected clusters correct. And the rule was wrong at first — threshold
   0.5 gave 10 false positives, all separate fires in the same municipality.
   We measured it, fixed it to 0.8, and show the numbers. Recall we cannot
   claim, because BIPAD has no ground-truth labels — and we say that too."

## Closing argument
"We built this from Nepal, on Nepal's own open data, for the next billion
people who live with disasters. It is free to run, it works on a bad
connection, and the same desk works in every flood and earthquake country
on Earth."

## If something fails live
- **BIPAD slow/down:** the banner switches to `cached` or `sample` — point at
  it and say so. The demo continues on real cached data.
- **Map tiles blocked:** the ranked queue and evidence panel still work;
  the list is the product, the map is the garnish. Say so.
- **Rainfall missing for an incident:** the evidence panel says "not fetched
  for this incident (only top 15 are fetched)" — that is by design, not a bug.
- **No disaster happening today:** that is why the replay exists. It is real
  data, honestly labelled.

## Questions judges will ask (and the answers)
- *"Why no LLM?"* — "The facts are decided by deterministic rules you can
  audit. An LLM would only write the prose. We show the weights and the
  evidence chain instead of asking you to trust a model."
- *"Why is the data old?"* — "BIPAD's API returns real incidents but the
  newest is January 2025 and it ignores date filters. We verified that live
  and we show the dates instead of hiding them. The pipeline is what we are
  demonstrating; the feed freshness is a BIPAD limitation we document."
- *"Would officials actually use it?"* — "Unvalidated — that is our stated
  next step: one 20-minute conversation with a district official. We do not
  claim adoption we have not measured."
