"""Aapda Desk core pipeline — deterministic, no LLM, no black box.

Steps: normalize -> deduplicate -> geo-match -> priority score -> briefing.
Every function is pure and testable. Jensen can explain each one to judges.
"""
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------------------
# Hazard knowledge (from BIPAD /api/v1/hazard/, fetched live 2026-12-11)
# severity: 1-5, how dangerous the hazard type is on its own.
# ---------------------------------------------------------------------------
HAZARDS = {
    8:  ("Earthquake", "भूकम्प", 5),
    26: ("Glacial lake outburst", "हिमताल विस्फोट", 5),
    11: ("Flood", "बाढी", 5),
    17: ("Landslide", "पहिरो", 5),
    28: ("Inundation", "डुबान", 4),
    14: ("Heavy Rainfall", "भारी वर्षा", 4),
    19: ("Rainfall", "वर्षा", 3),
    10: ("Fire", "आगलागी", 4),
    12: ("Forest Fire", "वन डढेलो", 4),
    40: ("Gas explosion", "ग्यास विस्फोट", 4),
    43: ("Leakage (toxic gas)", "विषाक्त ग्यास चुहावट", 4),
    41: ("Leakage (chemical)", "रासायनिक चुहावट", 4),
    42: ("Leakage (radiation)", "विकिरण चुहावट", 4),
    5:  ("Bridge Collapse", "पुल भत्किनु", 4),
    1:  ("Aircraft Accident", "हवाई दुर्घटना", 4),
    15: ("Helicopter Crash", "हेलिकप्टर दुर्घटना", 4),
    3:  ("Avalanche", "हिमपहिरो", 4),
    23: ("Thunderbolt", "चट्याङ", 3),
    24: ("Wind Storm", "हावाहुरी", 3),
    22: ("Storm", "आँधी", 3),
    13: ("Hailstorm", "असिना", 3),
    27: ("Heat wave", "तातो हावा", 3),
    6:  ("Cold Wave", "शीतलहर", 3),
    21: ("Snow Storm", "हिमआँधी", 3),
    7:  ("Drowning", "डुबेर मृत्यु", 3),
    9:  ("Epidemic", "महामारी", 4),
    33: ("Pandemics", "महामारी", 4),
    20: ("Snake Bite", "सर्पदंश", 2),
    2:  ("Animal Incidents", "जनावर घटना", 2),
    35: ("Animal flu", "जनावर फ्लू", 2),
    16: ("High Altitude", "उच्च उचाइ", 2),
    4:  ("Boat Capsize", "डुङ्गा पल्टिनु", 3),
    46: ("Water Accident", "पानी दुर्घटना", 3),
    29: ("Soil Erosion", "माटो क्षय", 2),
    25: ("Drought", "खडेरी", 3),
    38: ("Famine", "अनिकाल", 4),
    39: ("Food poisoning", "खाद्य विषाक्तता", 3),
    37: ("Environmental pollution", "वातावरणीय प्रदूषण", 2),
    36: ("Deforestation", "वन फँडानी", 1),
    34: ("Road accident", "सडक दुर्घटना", 3),
    47: ("Response Accident", "उद्धार दुर्घटना", 3),
    31: ("Industrial disaster", "औद्योगिक विपत्ति", 4),
    32: ("Mine disaster", "खानी दुर्घटना", 4),
    30: ("Volcanic eruption", "ज्वालामुखी विस्फोट", 5),
    18: ("Other (Natural)", "अन्य (प्राकृतिक)", 2),
    45: ("Others (Non-Natural)", "अन्य (गैरप्राकृतिक)", 2),
    44: ("Microorganism attack", "सूक्ष्मजीव आक्रमण", 2),
}

def hazard_info(hazard_id):
    """Return (english name, nepali name, severity 1-5). Unknown -> generic."""
    return HAZARDS.get(hazard_id, ("Unknown hazard", "अज्ञात विपत्ति", 2))

# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------
def normalize_place(text):
    """Lowercase, strip Latin accents/punctuation, collapse spaces.

    Devanagari (and other scripts) must survive: the old version kept
    only [a-z0-9 ], so a Nepali-only title normalised to "" and could
    never deduplicate. Combining marks are dropped only after an
    ASCII base letter (cafe + accent -> cafe); Devanagari vowel signs
    are combining marks too, and dropping them would mangle the word.
    """
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", str(text))
    kept = []
    for i, c in enumerate(text):
        if unicodedata.combining(c) and i and text[i - 1].isascii() \
                and text[i - 1].isalpha():
            continue
        kept.append(c)
    text = unicodedata.normalize("NFC", "".join(kept)).lower()
    # Keep letters, digits and combining marks (Devanagari vowel signs
    # are marks, and a plain \w class would strip them back out).
    text = "".join(
        c if c == " " or c.isalnum()
        or unicodedata.category(c).startswith("M") else " "
        for c in text)
    return re.sub(r"\s+", " ", text).strip()

def place_tokens(text):
    return set(normalize_place(text).split())

NEPAL_TZ = timezone(timedelta(hours=5, minutes=45))


def parse_iso(s):
    """Parse an ISO timestamp. Naive values are read as Nepal time.

    BIPAD sends +05:45 offsets, but a naive timestamp used to crash
    score_cluster and dedup with "can't subtract offset-naive and
    offset-aware datetimes", taking the whole pipeline down for one
    record. Assuming local Nepal time keeps it usable and honest.
    """
    if not s or not isinstance(s, str):
        return None
    text = s.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=NEPAL_TZ)
    return parsed

def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, max(0.0, a))))

def _clean_number(value):
    """Float for a real finite number (or numeric string), else None."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _clean_loss(value):
    number = _clean_number(value)
    return number if number is not None and number >= 0 else None


def _clean_verified(value):
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1")
    return bool(value)


def normalize_incident(raw, hazards=None):
    """Turn one raw BIPAD incident dict into the app's incident record.

    Returns None if the record has no usable location or date. One
    malformed record must never crash the pipeline for the other 499:
    non-numeric or out-of-range coordinates, a string loss, or a
    "false" verified flag are all cleaned or dropped here.
    """
    if not isinstance(raw, dict):
        return None
    hazards = hazards or {}
    point = raw.get("point") if isinstance(raw.get("point"), dict) else {}
    coords = point.get("coordinates") or []
    if not isinstance(coords, (list, tuple)) or len(coords) != 2:
        return None
    lon = _clean_number(coords[0])
    lat = _clean_number(coords[1])
    if lat is None or lon is None or not -90 <= lat <= 90 \
            or not -180 <= lon <= 180:
        return None
    when = parse_iso(raw.get("incidentOn") or raw.get("reportedOn"))
    if when is None:
        return None
    hid = raw.get("hazard")
    name_en, name_ne, severity = hazard_info(hid)
    title = raw.get("title") if isinstance(raw.get("title"), str) else ""
    street = raw.get("streetAddress")
    return {
        "id": raw.get("id"),
        "source": "BIPAD",
        "source_id": raw.get("dataSourceId"),
        "reported_by": raw.get("source"),
        "title": title,
        "title_ne": raw.get("titleNe") if isinstance(raw.get("titleNe"), str) else "",
        "place": street if isinstance(street, str) and street else title,
        "hazard_id": hid,
        "hazard_en": name_en,
        "hazard_ne": name_ne,
        "severity": severity,
        "lat": lat,
        "lon": lon,
        "incident_on": when.isoformat(),
        "verified": _clean_verified(raw.get("verified")),
        "loss_npr": _clean_loss(raw.get("loss")),
        "place_key": normalize_place(title),
    }

# ---------------------------------------------------------------------------
# Deduplication
# Rule: same hazard + within 5 km + within 72 hours + place names overlap
# (or one place string contains the other). Canonical record = earliest,
# verified preferred. Everything merged is kept in the evidence list.
# ---------------------------------------------------------------------------
DEDUP_MAX_KM = 5.0
DEDUP_MAX_HOURS = 72.0

GENERIC_PLACE_WORDS = {"at", "in", "of", "the", "near"}

def _place_tokens(inc):
    """Tokens of the place/title, minus the hazard name and filler words.

    Two reports of the same incident often differ by one locality word
    ("Tapkhola, Halesi Tuwachung" vs "Halesi Tuwachung"), so we compare
    the remaining tokens instead of demanding an exact string match.
    """
    toks = set(inc["place_key"].split())
    toks -= {w.lower() for w in inc["hazard_en"].split()}
    toks -= set(normalize_place(inc.get("hazard_ne", "")).split())
    toks -= GENERIC_PLACE_WORDS
    return toks

def _place_match(a, b):
    ka, kb = a["place_key"], b["place_key"]
    if not ka or not kb:
        return False
    if ka == kb or ka in kb or kb in ka:
        return True
    ta, tb = _place_tokens(a), _place_tokens(b)
    if not ta or not tb:
        return False
    overlap = len(ta & tb) / max(1, min(len(ta), len(tb)))
    # 0.8, not 0.5: two fires in different wards of the same municipality
    # share most tokens ("Rangeli Municipality") but are different incidents.
    # Measured on 500 real BIPAD records (see eval/dedup_eval.md): 0.5 gave
    # 10 false-positive clusters, 0.8 gives none.
    return overlap >= 0.8

def _time_diff_hours(a, b):
    ta = parse_iso(a["incident_on"])
    tb = parse_iso(b["incident_on"])
    if ta is None or tb is None:
        return 10 ** 9
    return abs((ta - tb).total_seconds()) / 3600.0

def is_duplicate(a, b):
    """True if b looks like a second report of the same incident as a."""
    if a["hazard_id"] != b["hazard_id"]:
        return False
    if _time_diff_hours(a, b) > DEDUP_MAX_HOURS:
        return False
    if haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]) > DEDUP_MAX_KM:
        return False
    return _place_match(a, b)

def deduplicate(incidents):
    """Group incidents into clusters. Returns list of clusters (dicts).

    Each cluster: canonical incident + list of member incidents + reasons.
    Clusters are sorted by canonical incident date, newest first.
    """
    clusters = []
    # Sort by parsed instant, not string: mixed offsets (+05:45 vs
    # +00:00) make string order differ from chronological order.
    for inc in sorted(incidents,
                      key=lambda x: parse_iso(x["incident_on"]) or x["incident_on"]):
        placed = False
        for c in clusters:
            if is_duplicate(c["canonical"], inc):
                c["members"].append(inc)
                c["reasons"].append(
                    "Duplicate of #%s: same %s, %.1f km apart, %.0f h apart, "
                    "place names match (%s ~ %s)"
                    % (c["canonical"]["id"], inc["hazard_en"],
                       haversine_km(c["canonical"]["lat"], c["canonical"]["lon"],
                                    inc["lat"], inc["lon"]),
                       _time_diff_hours(c["canonical"], inc),
                       c["canonical"]["place"], inc["place"])
                )
                placed = True
                break
        if not placed:
            clusters.append({"canonical": inc, "members": [inc], "reasons": []})
    # Prefer verified canonical; keep earliest date as canonical otherwise.
    for c in clusters:
        verified = [m for m in c["members"] if m["verified"]]
        if verified:
            c["canonical"] = min(
                verified,
                key=lambda x: parse_iso(x["incident_on"]) or x["incident_on"])
    clusters.sort(
        key=lambda c: parse_iso(c["canonical"]["incident_on"])
        or c["canonical"]["incident_on"], reverse=True)
    return clusters

# ---------------------------------------------------------------------------
# Geo-matching: nearest quake, rainfall context
# ---------------------------------------------------------------------------
def nearest_quake(incident, quakes, max_km=150.0, max_days=14):
    """Nearest USGS quake within max_km and max_days before/after incident."""
    t = parse_iso(incident["incident_on"])
    best = None
    for q in quakes:
        qlat, qlon = _clean_number(q.get("lat")), _clean_number(q.get("lon"))
        if qlat is None or qlon is None or not -90 <= qlat <= 90 \
                or not -180 <= qlon <= 180:
            continue
        d = haversine_km(incident["lat"], incident["lon"], qlat, qlon)
        if d > max_km:
            continue
        qt = parse_iso(q.get("time"))
        # Exact elapsed time: .days truncates, so 14 days 23 hours
        # used to pass a 14 day window.
        if t is not None and qt is not None and \
                abs(qt - t) > timedelta(days=max_days):
            continue
        if best is None or d < best["distance_km"]:
            best = {"quake": q, "distance_km": round(d, 1)}
    return best

# ---------------------------------------------------------------------------
# Priority scoring — transparent weighted sum, 0-100. Weights are public.
# ---------------------------------------------------------------------------
WEIGHTS = {
    "severity": 30,        # hazard severity 1-5 -> up to 30
    "corroboration": 25,   # more independent reports -> higher
    "recency": 20,         # newer -> higher (decays over 30 days)
    "verified": 10,        # BIPAD-verified reports count
    "loss": 10,            # reported NPR loss
    "rainfall": 5,         # heavy rain at the location in last 7 days
}
SEVERITY_POINTS = {1: 6, 2: 12, 3: 18, 4: 24, 5: 30}

def score_cluster(cluster, rainfall_mm_7d=None, now=None):
    """Return (score 0-100, breakdown dict). All inputs are visible to judges."""
    now = now or datetime.now(timezone.utc)
    canon = cluster["canonical"]
    n = len(cluster["members"])
    breakdown = {}
    breakdown["severity"] = SEVERITY_POINTS.get(canon["severity"], 12)
    breakdown["corroboration"] = min(25, (n - 1) * 8 + (5 if n >= 2 else 0))
    t = parse_iso(canon["incident_on"])
    age_days = max(0.0, (now - t).total_seconds() / 86400.0) if t else 30.0
    breakdown["recency"] = round(max(0.0, 20.0 * (1 - age_days / 30.0)), 1)
    breakdown["verified"] = 10 if canon["verified"] else 0
    loss = _clean_loss(canon.get("loss_npr")) or 0
    breakdown["loss"] = 10 if loss >= 500000 else (6 if loss >= 100000 else (3 if loss > 0 else 0))
    rain = _clean_number(rainfall_mm_7d) or 0
    breakdown["rainfall"] = 5 if rain >= 50 else (3 if rain >= 20 else (1 if rain >= 5 else 0))
    total = round(min(100, sum(breakdown.values())), 1)
    return total, breakdown

def priority_band(score):
    if score >= 70:
        return "HIGH"
    if score >= 45:
        return "MEDIUM"
    return "LOW"

# ---------------------------------------------------------------------------
# Briefing — template based, bilingual. Every line carries its evidence.
# No LLM: the facts come from the pipeline, the prose is a fixed template.
# ---------------------------------------------------------------------------
def _fmt_date(iso):
    t = parse_iso(iso)
    return t.strftime("%d %b %Y") if t else iso

def build_briefing(clusters, quakes, rainfall_by_cluster, lang="en", now=None,
                   generated_from="live"):
    """Build a briefing dict. clusters: scored clusters (with score/band).
    rainfall_by_cluster: {cluster_index: mm in last 7 days}.
    """
    now = now or datetime.now(timezone.utc)
    lines = []
    for i, c in enumerate(clusters):
        canon = c["canonical"]
        rain = rainfall_by_cluster.get(i)
        ev = ["BIPAD incident #%s (%s, %s, verified=%s)"
              % (canon["id"], canon["hazard_en"], _fmt_date(canon["incident_on"]),
                 "yes" if canon["verified"] else "no")]
        if len(c["members"]) > 1:
            ev.append("%d reports of the same incident (dedup: %s)"
                      % (len(c["members"]), "; ".join(c["reasons"][:1])))
        q = nearest_quake(canon, quakes)
        if q:
            mag = _clean_number(q["quake"].get("mag"))
            ev.append("USGS earthquake %s, %s, %.0f km away"
                      % ("M%.1f" % mag if mag is not None else "magnitude unknown",
                         q["quake"].get("place") or "place unknown",
                         q["distance_km"]))
        if rain is not None:
            ev.append("NASA POWER rainfall last 7 days at this location: %.1f mm" % rain)
        lines.append({
            "rank": i + 1,
            "title": canon["title"],
            "title_ne": canon["title_ne"],
            "place": canon["place"],
            "hazard_en": canon["hazard_en"],
            "hazard_ne": canon["hazard_ne"],
            "date": _fmt_date(canon["incident_on"]),
            "score": c["score"],
            "band": c["band"],
            "breakdown": c["breakdown"],
            "reports": len(c["members"]),
            "verified": canon["verified"],
            "evidence": ev,
        })
    if lang == "ne":
        header = ("आपदा डेस्क — स्थिति विवरण\n"
                  "मिति: %s | स्रोत: BIPAD, USGS, NASA POWER | %s\n"
                  "यो विवरण सिफारिस हो, आदेश होइन। प्रत्येक लाइनको प्रमाण हेर्नुहोस्।"
                  % (now.strftime("%d %b %Y"), generated_from))
    else:
        header = ("AAPDA DESK — SITUATION BRIEFING\n"
                  "Date: %s | Sources: BIPAD, USGS, NASA POWER | %s\n"
                  "This briefing recommends, it does not order. "
                  "Check the evidence on every line."
                  % (now.strftime("%d %b %Y"), generated_from))
    return {"lang": lang, "header": header, "generated_at": now.isoformat(),
            "generated_from": generated_from, "lines": lines,
            "total_reports": sum(len(c["members"]) for c in clusters),
            "total_incidents": len(clusters)}
