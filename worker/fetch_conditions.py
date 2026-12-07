"""PeakView Weather & Live Cam Worker.

Fetches global mountain forecasts from the MET Norway Locationforecast 2.0 API
(commercial/ad-safe under CC BY 4.0 with attribution and compliant User-Agent),
deduplicates calls onto a ~0.25 deg / 400 m elevation grid so thousands of
mountain hubs update quickly and politely, resolves YouTube live stream IDs,
and writes compact web/data/mountains.json + per-grid web/data/forecasts/*.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import requests

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent
EXPANDED_SEED = Path(__file__).resolve().parent / "expanded_mountains.json"
DEFAULT_SEED = EXPANDED_SEED if EXPANDED_SEED.exists() else (Path(__file__).resolve().parent / "seed_mountains.json")
DEFAULT_OUT = ROOT_DIR / "web" / "data" / "mountains.json"
FORECASTS_DIR = ROOT_DIR / "web" / "data" / "forecasts"
CACHE_PATH = Path(__file__).resolve().parent / ".cache" / "met_cache.json"

MET_URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
USER_AGENT = "PeakViewMap/1.0 (https://github.com/kunsergio117/peakview)"


def parse_iso(ts: str) -> dt.datetime:
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def load_cache(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_cache(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def classify_visibility(cloud_pct: float, precip_1h: float) -> str:
    if precip_1h >= 1.5 and cloud_pct >= 60:
        return "Cloudy / Low Visibility"
    if cloud_pct < 30:
        return "Clear Views"
    if cloud_pct <= 70:
        return "Partial Clouds"
    return "Cloudy / Low Visibility"


def snow_ratio_for_temp(temp_c: float) -> float:
    if temp_c > 1.0:
        return 0.0
    if temp_c > 0.0:
        return 0.4
    if temp_c <= -6.0:
        return 1.3
    return 1.0


def estimate_freezing_level(elevation_m: int, temp_c: float) -> int:
    return max(0, round(elevation_m + (temp_c / 6.5) * 1000))


def grid_cell_for(lat: float, lng: float, elevation_m: int) -> tuple[str, float, float, int]:
    glat = round(round(lat / 0.25) * 0.25, 2)
    glng = round(round(lng / 0.25) * 0.25, 2)
    galt = max(0, round(elevation_m / 400) * 400)
    key = f"{glat:.2f}_{glng:.2f}_{galt}".replace(".", "p").replace("-", "m")
    return key, glat, glng, galt


def summarize_met(payload: dict[str, Any], elevation_m: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    timeseries = payload.get("properties", {}).get("timeseries", [])
    if not timeseries:
        return {}, []

    first = timeseries[0]
    first_time = parse_iso(first["time"])
    instant = first.get("data", {}).get("instant", {}).get("details", {})

    temp_c = round(float(instant.get("air_temperature", 0.0)), 1)
    wind_ms = float(instant.get("wind_speed", 0.0))
    wind_kmh = round(wind_ms * 3.6)
    cloud_pct = round(float(instant.get("cloud_area_fraction", 50.0)))
    humidity = round(float(instant.get("relative_humidity", 50.0)))

    next_1h = first.get("data", {}).get("next_1_hours", {})
    next_6h = first.get("data", {}).get("next_6_hours", {})
    symbol = (
        next_1h.get("summary", {}).get("symbol_code")
        or next_6h.get("summary", {}).get("symbol_code")
        or "cloudy"
    )
    precip_1h = float(
        next_1h.get("details", {}).get("precipitation_amount")
        or (next_6h.get("details", {}).get("precipitation_amount", 0.0) / 6.0)
        or 0.0
    )

    cutoff_24h = first_time + dt.timedelta(hours=24)
    snow_24h_cm = 0.0
    covered_until = first_time

    daily_buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"temps": [], "clouds": [], "precip_mm": 0.0, "snow_cm": 0.0}
    )

    for entry in timeseries:
        t = parse_iso(entry["time"])
        data = entry.get("data", {})
        det = data.get("instant", {}).get("details", {})
        t_c = float(det.get("air_temperature", temp_c))
        c_pct = float(det.get("cloud_area_fraction", cloud_pct))
        day_key = t.strftime("%Y-%m-%d")

        bucket = daily_buckets[day_key]
        bucket["temps"].append(t_c)
        bucket["clouds"].append(c_pct)

        n1 = data.get("next_1_hours")
        n6 = data.get("next_6_hours")
        step_precip = 0.0
        step_hours = 0

        if n1:
            step_precip = float(n1.get("details", {}).get("precipitation_amount", 0.0))
            step_hours = 1
        elif n6 and t >= covered_until:
            step_precip = float(n6.get("details", {}).get("precipitation_amount", 0.0))
            step_hours = 6

        if step_hours > 0 and t >= covered_until:
            covered_until = t + dt.timedelta(hours=step_hours)
            step_snow = step_precip * snow_ratio_for_temp(t_c)
            bucket["precip_mm"] += step_precip
            bucket["snow_cm"] += step_snow
            if t < cutoff_24h:
                snow_24h_cm += step_snow

    daily_forecast = []
    for day_key in sorted(daily_buckets.keys())[:7]:
        b = daily_buckets[day_key]
        daily_forecast.append(
            {
                "date": day_key,
                "temp_min_c": round(min(b["temps"]), 1),
                "temp_max_c": round(max(b["temps"]), 1),
                "cloud_avg_pct": round(sum(b["clouds"]) / len(b["clouds"])),
                "precip_mm": round(b["precip_mm"], 1),
                "snow_cm": round(b["snow_cm"], 1),
            }
        )

    conditions = {
        "temp_c": temp_c,
        "wind_kmh": wind_kmh,
        "humidity_pct": humidity,
        "cloud_cover_pct": cloud_pct,
        "snow_24h_cm": round(snow_24h_cm, 1),
        "freezing_level_m": estimate_freezing_level(elevation_m, temp_c),
        "visibility_status": classify_visibility(cloud_pct, precip_1h),
        "weather_icon": symbol,
    }
    return conditions, daily_forecast


def resolve_youtube_live(session: requests.Session, cam: dict[str, Any]) -> dict[str, Any]:
    live_url = cam.get("youtube_live_url")
    if not live_url:
        return cam
    try:
        resp = session.get(live_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        if resp.status_code == 200:
            m = re.search(
                r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([^"&]+)"',
                resp.text,
            )
            if m:
                updated = dict(cam)
                updated["embed_url"] = f"https://www.youtube-nocookie.com/embed/{m.group(1)}"
                return updated
    except requests.RequestException:
        pass
    return cam


def run(seed_path: Path, out_path: Path, skip_youtube: bool = False) -> None:
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    locations = seed.get("locations", [])
    cache = load_cache(CACHE_PATH)
    cache_lock = threading.Lock()
    now = dt.datetime.now(dt.timezone.utc)

    # Deduplicate MET Norway queries by 0.25 deg / 400 m grid cell
    grid_cells: dict[str, tuple[float, float, int]] = {}
    loc_grid_map: list[str] = []
    for loc in locations:
        gkey, glat, glng, galt = grid_cell_for(
            float(loc["lat"]), float(loc["lng"]), int(loc.get("elevation_m") or 1000)
        )
        grid_cells[gkey] = (glat, glng, galt)
        loc_grid_map.append(gkey)

    print(
        f"Fetching MET Norway conditions for {len(locations)} mountains across {len(grid_cells)} weather grid cells..."
    )

    thread_local = threading.local()

    def get_session() -> requests.Session:
        if not hasattr(thread_local, "session"):
            thread_local.session = requests.Session()
        return thread_local.session

    def fetch_cell(item: tuple[str, tuple[float, float, int]]) -> tuple[str, dict[str, Any] | None]:
        gkey, (glat, glng, galt) = item
        with cache_lock:
            cached = cache.get(gkey)
        if cached and cached.get("expires_at"):
            try:
                if parse_iso(cached["expires_at"]) > now:
                    return gkey, cached["payload"]
            except ValueError:
                pass

        headers = {"User-Agent": USER_AGENT}
        if cached and cached.get("last_modified"):
            headers["If-Modified-Since"] = cached["last_modified"]

        params = {"lat": glat, "lon": glng, "altitude": galt}
        sess = get_session()
        try:
            resp = sess.get(MET_URL, params=params, headers=headers, timeout=20)
        except requests.RequestException:
            return gkey, cached["payload"] if cached else None

        if resp.status_code == 304 and cached:
            return gkey, cached["payload"]

        if resp.status_code != 200:
            return gkey, cached["payload"] if cached else None

        payload = resp.json()
        expires_at = (now + dt.timedelta(hours=1)).isoformat()
        if resp.headers.get("Expires"):
            try:
                expires_at = (
                    dt.datetime.strptime(resp.headers["Expires"], "%a, %d %b %Y %H:%M:%S GMT")
                    .replace(tzinfo=dt.timezone.utc)
                    .isoformat()
                )
            except ValueError:
                pass

        with cache_lock:
            cache[gkey] = {
                "expires_at": expires_at,
                "last_modified": resp.headers.get("Last-Modified"),
                "payload": payload,
            }
        time.sleep(0.03)
        return gkey, payload

    cell_summaries: dict[str, tuple[dict[str, Any], list[dict[str, Any]]]] = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        for idx, (gkey, payload) in enumerate(ex.map(fetch_cell, grid_cells.items()), start=1):
            if payload:
                _, _, galt = grid_cells[gkey]
                cell_summaries[gkey] = summarize_met(payload, galt)
            if idx % 200 == 0 or idx == len(grid_cells):
                print(f"  MET grid progress: {idx}/{len(grid_cells)}")

    save_cache(CACHE_PATH, cache)

    # Write per-grid 7-day forecast JSON files for fast on-demand loading
    FORECASTS_DIR.mkdir(parents=True, exist_ok=True)
    for gkey, (_, daily) in cell_summaries.items():
        (FORECASTS_DIR / f"{gkey}.json").write_text(
            json.dumps(daily, separators=(",", ":")), encoding="utf-8"
        )

    session = requests.Session()
    enriched: list[dict[str, Any]] = []
    for loc, gkey in zip(locations, loc_grid_map):
        summary, _ = cell_summaries.get(gkey, ({}, []))
        cams = []
        for cam in loc.get("cams", []):
            resolved = cam if skip_youtube else resolve_youtube_live(session, cam)
            clean_cam = {k: v for k, v in resolved.items() if k != "youtube_live_url"}
            cams.append(clean_cam)

        enriched.append(
            {
                "id": loc["id"],
                "name": loc["name"],
                "region": loc["region"],
                "macro_region": loc["macro_region"],
                "country": loc["country"],
                "category": loc.get("category", ["hike"]),
                "lat": loc["lat"],
                "lng": loc["lng"],
                "elevation_m": int(loc.get("elevation_m") or 1000),
                "timezone": loc.get("timezone"),
                "grid_key": gkey,
                "cams": cams,
                "conditions": summary,
            }
        )

    output = {
        "generated_at": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "source_attribution": "Weather forecast data from MET Norway Locationforecast 2.0 (CC BY 4.0).",
        "locations": enriched,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(output, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(enriched)} locations to {out_path} ({out_path.stat().st_size} bytes).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch live mountain weather & cam metadata.")
    parser.add_argument("--seed", type=Path, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--skip-youtube", action="store_true")
    args = parser.parse_args()
    run(args.seed, args.out, skip_youtube=args.skip_youtube)


if __name__ == "__main__":
    main()
