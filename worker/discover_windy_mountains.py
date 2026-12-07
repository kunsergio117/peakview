"""Discover and cluster global mountain webcams from Windy Webcams API v3.

Merges curated peaks from seed_mountains.json with thousands of active
Windy 'mountain' webcams across 65+ countries, clusters overlapping cams
within ~6 km into rich multi-cam mountain hubs, enriches static elevations
in batches via Open-Meteo Elevation DEM, and writes worker/expanded_mountains.json.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import requests

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

WORKER_DIR = Path(__file__).resolve().parent
SEED_PATH = WORKER_DIR / "seed_mountains.json"
CACHE_WINDY = WORKER_DIR / ".cache" / "windy_global_mountain_cams.json"
CACHE_ELEV = WORKER_DIR / ".cache" / "elevations_cache.json"
OUT_PATH = WORKER_DIR / "expanded_mountains.json"

COUNTRY_MACRO_REGION = {
    "Japan": "Japan & East Asia",
    "South Korea": "Japan & East Asia",
    "Taiwan": "Japan & East Asia",
    "China": "China Ski & Scenic Peaks",
    "Switzerland": "European Alps",
    "Austria": "European Alps",
    "Italy": "European Alps",
    "France": "European Alps",
    "Germany": "European Alps",
    "Liechtenstein": "European Alps",
    "Slovenia": "European Alps",
    "Andorra": "Pyrenees & Iberia",
    "Spain": "Pyrenees & Iberia",
    "Portugal": "Pyrenees & Iberia",
    "Norway": "Scandinavia & North Atlantic",
    "Sweden": "Scandinavia & North Atlantic",
    "Finland": "Scandinavia & North Atlantic",
    "Iceland": "Scandinavia & North Atlantic",
    "United Kingdom": "Scandinavia & North Atlantic",
    "Ireland": "Scandinavia & North Atlantic",
    "United States": "North America",
    "Canada": "North America",
    "Mexico": "North America",
    "Argentina": "Andes & Latin America",
    "Chile": "Andes & Latin America",
    "Peru": "Andes & Latin America",
    "Colombia": "Andes & Latin America",
    "Ecuador": "Andes & Latin America",
    "Bolivia": "Andes & Latin America",
    "Guatemala": "Andes & Latin America",
    "Nicaragua": "Andes & Latin America",
    "Costa Rica": "Andes & Latin America",
    "New Zealand": "Oceania",
    "Australia": "Oceania",
    "Nepal": "Himalayas & Central Asia",
    "India": "Himalayas & Central Asia",
    "Pakistan": "Himalayas & Central Asia",
    "Kazakhstan": "Himalayas & Central Asia",
    "Kyrgyzstan": "Himalayas & Central Asia",
    "Georgia": "Caucasus & Middle East",
    "Azerbaijan": "Caucasus & Middle East",
    "Armenia": "Caucasus & Middle East",
    "Turkey": "Caucasus & Middle East",
    "Lebanon": "Caucasus & Middle East",
}


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "peak"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def macro_region_for(country: str) -> str:
    if country in COUNTRY_MACRO_REGION:
        return COUNTRY_MACRO_REGION[country]
    return "Central & Eastern Europe & Global"


def load_windy_cams(api_key: str, refresh: bool = False) -> list[dict[str, Any]]:
    if CACHE_WINDY.exists() and not refresh:
        return json.loads(CACHE_WINDY.read_text(encoding="utf-8"))

    if not api_key:
        print("[warn] No WINDY_API_KEY provided and no Windy global cache found.")
        return []

    session = requests.Session()
    countries = session.get(
        "https://api.windy.com/webcams/api/v3/countries",
        headers={"x-windy-api-key": api_key},
        timeout=15,
    ).json()
    codes = [c["code"] for c in countries]

    def get_total(code: str) -> tuple[str, int]:
        r = requests.get(
            "https://api.windy.com/webcams/api/v3/webcams",
            params={"categories": "mountain", "countries": code, "limit": 1},
            headers={"x-windy-api-key": api_key},
            timeout=12,
        )
        if r.status_code == 200:
            return (code, r.json().get("total", 0))
        return (code, 0)

    with ThreadPoolExecutor(max_workers=8) as ex:
        totals = [x for x in ex.map(get_total, codes) if x[1] > 0]

    tasks = []
    for code, total in totals:
        max_off = min(total, 1050)
        for off in range(0, max_off, 50):
            if off <= 1000:
                tasks.append((code, off))

    def fetch_page(task: tuple[str, int]) -> list[dict[str, Any]]:
        code, offset = task
        r = requests.get(
            "https://api.windy.com/webcams/api/v3/webcams",
            params={
                "categories": "mountain",
                "countries": code,
                "limit": 50,
                "offset": offset,
                "include": "urls,player,location",
            },
            headers={"x-windy-api-key": api_key},
            timeout=20,
        )
        if r.status_code != 200:
            return []
        return r.json().get("webcams", [])

    all_cams: dict[int, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for page in ex.map(fetch_page, tasks):
            for w in page:
                if w.get("status") == "active":
                    all_cams[w["webcamId"]] = w

    result = list(all_cams.values())
    CACHE_WINDY.parent.mkdir(parents=True, exist_ok=True)
    CACHE_WINDY.write_text(json.dumps(result), encoding="utf-8")
    return result


def to_cam_obj(w: dict[str, Any]) -> dict[str, Any] | None:
    player = w.get("player") or {}
    embed = None
    if isinstance(player, dict):
        live_val = player.get("live")
        day_val = player.get("day")
        if isinstance(live_val, str) and live_val:
            embed = live_val
        elif isinstance(day_val, str) and day_val:
            embed = day_val
    urls = w.get("urls") or {}
    detail = urls.get("detail") or urls.get("provider")
    if not embed and not detail:
        return None
    loc = w.get("location") or {}
    lat, lng = loc.get("latitude"), loc.get("longitude")
    return {
        "title": w.get("title", "Mountain Webcam"),
        "type": "windy" if embed else "link",
        "embed_url": embed,
        "source_url": detail or f"https://www.windy.com/-Webcams/webcams?{lat},{lng},11",
    }


def enrich_elevations(hubs: list[dict[str, Any]]) -> None:
    elev_cache: dict[str, int] = {}
    if CACHE_ELEV.exists():
        try:
            elev_cache = json.loads(CACHE_ELEV.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            elev_cache = {}

    missing = []
    for h in hubs:
        if h.get("elevation_m") is not None:
            continue
        k = f"{h['lat']:.4f},{h['lng']:.4f}"
        if k in elev_cache:
            h["elevation_m"] = elev_cache[k]
        else:
            missing.append((h, k))

    if missing:
        print(f"Fetching elevation DEM for {len(missing)} hubs...")
        for i in range(0, len(missing), 100):
            batch = missing[i : i + 100]
            lats = ",".join(f"{h['lat']:.4f}" for h, _ in batch)
            lngs = ",".join(f"{h['lng']:.4f}" for h, _ in batch)
            try:
                r = requests.get(
                    "https://api.open-meteo.com/v1/elevation",
                    params={"latitude": lats, "longitude": lngs},
                    timeout=15,
                )
                if r.status_code == 200:
                    elevs = r.json().get("elevation", [])
                    for (h, k), el in zip(batch, elevs):
                        val = max(0, round(float(el or 500)))
                        h["elevation_m"] = val
                        elev_cache[k] = val
            except requests.RequestException:
                pass

        for h, _ in missing:
            if h.get("elevation_m") is None:
                h["elevation_m"] = 1000

        CACHE_ELEV.parent.mkdir(parents=True, exist_ok=True)
        CACHE_ELEV.write_text(json.dumps(elev_cache), encoding="utf-8")


def build_expanded(refresh_windy: bool = False) -> None:
    seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    curated = seed.get("locations", [])
    api_key = os.environ.get("WINDY_API_KEY", "").strip()
    windy_raw = load_windy_cams(api_key, refresh=refresh_windy)
    print(f"Loaded {len(curated)} curated peaks + {len(windy_raw)} active Windy mountain cams.")

    # Start with all curated peaks
    hubs: list[dict[str, Any]] = []
    for loc in curated:
        item = dict(loc)
        item["cams"] = list(loc.get("cams", []))
        hubs.append(item)

    # Sort Windy cams by viewCount descending so best-known cams name each hub
    windy_sorted = sorted(windy_raw, key=lambda w: int(w.get("viewCount") or 0), reverse=True)

    # Bucket hubs on ~6 km spatial hash for fast O(1) neighbor merge
    spatial: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    for h in hubs:
        spatial[(round(h["lat"] / 0.06), round(h["lng"] / 0.06))].append(h)

    used_ids = {h["id"] for h in hubs}

    for w in windy_sorted:
        loc = w.get("location") or {}
        lat = loc.get("latitude")
        lng = loc.get("longitude")
        if lat is None or lng is None:
            continue
        cam_obj = to_cam_obj(w)
        if not cam_obj:
            continue

        bx, by = round(lat / 0.06), round(lng / 0.06)
        matched_hub = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for cand in spatial.get((bx + dx, by + dy), []):
                    if haversine_km(lat, lng, cand["lat"], cand["lng"]) <= 6.0:
                        matched_hub = cand
                        break
                if matched_hub:
                    break
            if matched_hub:
                break

        if matched_hub:
            existing_urls = {c.get("embed_url") or c.get("source_url") for c in matched_hub["cams"]}
            key_url = cam_obj.get("embed_url") or cam_obj.get("source_url")
            if key_url not in existing_urls and len(matched_hub["cams"]) < 5:
                matched_hub["cams"].append(cam_obj)
            continue

        country = (loc.get("country") or "Unknown").strip()
        country_code = (loc.get("country_code") or "xx").lower()
        city = (loc.get("city") or "").strip()
        region = (loc.get("region") or "").strip()
        title = (w.get("title") or city or "Mountain Webcam").strip()

        # Clean concise hub name
        display_name = city if (city and city.lower() != "unknown") else title.split(":")[0].strip()[:48]
        region_label = ", ".join(p for p in [region, country] if p and p.lower() != "unknown") or country

        base_id = f"{country_code}-{slugify(display_name)[:32]}-{w['webcamId']}"
        while base_id in used_ids:
            base_id = f"{base_id}-x"
        used_ids.add(base_id)

        new_hub = {
            "id": base_id,
            "name": display_name,
            "region": region_label,
            "macro_region": macro_region_for(country),
            "country": country,
            "category": ["hike", "ski"],
            "lat": round(float(lat), 4),
            "lng": round(float(lng), 4),
            "elevation_m": None,
            "timezone": None,
            "cams": [cam_obj],
        }
        hubs.append(new_hub)
        spatial[(bx, by)].append(new_hub)

    enrich_elevations(hubs)

    OUT_PATH.write_text(json.dumps({"locations": hubs}, ensure_ascii=False), encoding="utf-8")
    countries_count = len({h["country"] for h in hubs})
    total_cams = sum(len(h["cams"]) for h in hubs)
    print(f"Built {len(hubs)} mountain hubs ({total_cams} cams across {countries_count} countries) -> {OUT_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Expand seed mountains with global Windy mountain webcams.")
    parser.add_argument("--refresh-windy", action="store_true")
    args = parser.parse_args()
    build_expanded(refresh_windy=args.refresh_windy)


if __name__ == "__main__":
    main()
