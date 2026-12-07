"""PeakView Weather & Live Cam Worker.

Fetches global mountain forecasts from the MET Norway Locationforecast 2.0 API
(commercial/ad-safe under CC BY 4.0 with attribution and compliant User-Agent),
optionally resolves live YouTube stream IDs and Windy Webcams v3 feeds, and
writes minified static JSON to web/data/mountains.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import requests

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SEED = Path(__file__).resolve().parent / "seed_mountains.json"
DEFAULT_OUT = ROOT_DIR / "web" / "data" / "mountains.json"
CACHE_PATH = Path(__file__).resolve().parent / ".cache" / "met_cache.json"
WINDY_CACHE_PATH = Path(__file__).resolve().parent / ".cache" / "windy_cache.json"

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
    """Estimate cm of snow per mm of liquid water equivalent."""
    if temp_c > 1.0:
        return 0.0
    if temp_c > 0.0:
        return 0.4  # wet snow / sleet transition
    if temp_c <= -6.0:
        return 1.3  # dry alpine powder (~13:1)
    return 1.0      # standard ~10:1 snow ratio


def estimate_freezing_level(elevation_m: int, temp_c: float) -> int:
    # Standard environmental lapse rate ~6.5 C per 1000 m
    level = round(elevation_m + (temp_c / 6.5) * 1000)
    return max(0, level)


def fetch_met_forecast(
    session: requests.Session,
    lat: float,
    lng: float,
    elevation_m: int,
    cache: dict[str, Any],
) -> dict[str, Any] | None:
    key = f"{lat:.4f},{lng:.4f},{int(elevation_m)}"
    now = dt.datetime.now(dt.timezone.utc)
    cached = cache.get(key)

    if cached and cached.get("expires_at"):
        try:
            if parse_iso(cached["expires_at"]) > now:
                return cached["payload"]
        except ValueError:
            pass

    headers = {"User-Agent": USER_AGENT}
    if cached and cached.get("last_modified"):
        headers["If-Modified-Since"] = cached["last_modified"]

    params = {
        "lat": round(lat, 4),
        "lon": round(lng, 4),
        "altitude": int(elevation_m),
    }

    try:
        resp = session.get(MET_URL, params=params, headers=headers, timeout=20)
    except requests.RequestException as exc:
        print(f"  [warn] MET request failed for {key}: {exc}")
        return cached["payload"] if cached else None

    if resp.status_code == 304 and cached:
        expires_hdr = resp.headers.get("Expires")
        if expires_hdr:
            try:
                exp = dt.datetime.strptime(expires_hdr, "%a, %d %b %Y %H:%M:%S GMT").replace(
                    tzinfo=dt.timezone.utc
                )
                cached["expires_at"] = exp.isoformat()
            except ValueError:
                pass
        return cached["payload"]

    if resp.status_code != 200:
        print(f"  [warn] MET HTTP {resp.status_code} for {key}")
        return cached["payload"] if cached else None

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

    cache[key] = {
        "expires_at": expires_at,
        "last_modified": resp.headers.get("Last-Modified"),
        "payload": payload,
    }
    time.sleep(0.12)
    return payload


def summarize_met(payload: dict[str, Any], elevation_m: int) -> dict[str, Any]:
    timeseries = payload.get("properties", {}).get("timeseries", [])
    if not timeseries:
        return {}

    first = timeseries[0]
    first_time = parse_iso(first["time"])
    instant = first.get("data", {}).get("instant", {}).get("details", {})

    temp_c = round(float(instant.get("air_temperature", 0.0)), 1)
    wind_ms = float(instant.get("wind_speed", 0.0))
    wind_kmh = round(wind_ms * 3.6)
    wind_dir = round(float(instant.get("wind_from_direction", 0.0)))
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
    precip_24h_mm = 0.0
    covered_until = first_time

    daily_buckets: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "temps": [],
            "clouds": [],
            "precip_mm": 0.0,
            "snow_cm": 0.0,
            "symbols": [],
        }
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
        sym = None

        if n1:
            step_precip = float(n1.get("details", {}).get("precipitation_amount", 0.0))
            step_hours = 1
            sym = n1.get("summary", {}).get("symbol_code")
        elif n6 and t >= covered_until:
            step_precip = float(n6.get("details", {}).get("precipitation_amount", 0.0))
            step_hours = 6
            sym = n6.get("summary", {}).get("symbol_code")

        if sym:
            bucket["symbols"].append(sym)

        if step_hours > 0 and t >= covered_until:
            covered_until = t + dt.timedelta(hours=step_hours)
            step_snow = step_precip * snow_ratio_for_temp(t_c)
            bucket["precip_mm"] += step_precip
            bucket["snow_cm"] += step_snow

            if t < cutoff_24h:
                precip_24h_mm += step_precip
                snow_24h_cm += step_snow

    daily_forecast = []
    for day_key in sorted(daily_buckets.keys())[:7]:
        b = daily_buckets[day_key]
        syms = b["symbols"]
        chosen_sym = syms[len(syms) // 2] if syms else symbol
        daily_forecast.append(
            {
                "date": day_key,
                "temp_min_c": round(min(b["temps"]), 1),
                "temp_max_c": round(max(b["temps"]), 1),
                "cloud_avg_pct": round(sum(b["clouds"]) / len(b["clouds"])),
                "precip_mm": round(b["precip_mm"], 1),
                "snow_cm": round(b["snow_cm"], 1),
                "weather_icon": chosen_sym,
            }
        )

    return {
        "temp_c": temp_c,
        "wind_kmh": wind_kmh,
        "wind_dir_deg": wind_dir,
        "humidity_pct": humidity,
        "cloud_cover_pct": cloud_pct,
        "precip_1h_mm": round(precip_1h, 1),
        "precip_24h_mm": round(precip_24h_mm, 1),
        "snow_24h_cm": round(snow_24h_cm, 1),
        "freezing_level_m": estimate_freezing_level(elevation_m, temp_c),
        "visibility_status": classify_visibility(cloud_pct, precip_1h),
        "weather_icon": symbol,
        "daily_forecast": daily_forecast,
    }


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
                video_id = m.group(1)
                updated = dict(cam)
                updated["embed_url"] = f"https://www.youtube-nocookie.com/embed/{video_id}"
                return updated
    except requests.RequestException:
        pass
    return cam


def fetch_windy_cams(
    session: requests.Session,
    lat: float,
    lng: float,
    api_key: str,
    windy_cache: dict[str, Any],
) -> list[dict[str, Any]]:
    if not api_key:
        return []
    key = f"{lat:.3f},{lng:.3f}"
    now = dt.datetime.now(dt.timezone.utc)
    cached = windy_cache.get(key)
    if cached and cached.get("expires_at"):
        try:
            if parse_iso(cached["expires_at"]) > now:
                return cached["cams"]
        except ValueError:
            pass

    url = "https://api.windy.com/webcams/api/v3/webcams"
    params = {
        "nearby": f"{lat},{lng},30",
        "limit": 3,
        "include": "urls,player,images",
    }
    try:
        resp = session.get(url, params=params, headers={"x-windy-api-key": api_key}, timeout=12)
        if resp.status_code != 200:
            print(f"  [warn] Windy HTTP {resp.status_code} for {key}")
            return cached["cams"] if cached else []
        cams = []
        for item in resp.json().get("webcams", []):
            if item.get("status") and item.get("status") != "active":
                continue
            player = item.get("player") or {}
            # Windy API v3 returns direct URL strings under player.live / player.day / player.month
            embed = None
            if isinstance(player, dict):
                live_val = player.get("live")
                day_val = player.get("day")
                if isinstance(live_val, str) and live_val:
                    embed = live_val
                elif isinstance(day_val, str) and day_val:
                    embed = day_val
                elif isinstance(day_val, dict):
                    embed = day_val.get("embed")

            urls = item.get("urls") or {}
            detail = urls.get("detail") or urls.get("provider")
            if embed or detail:
                cams.append(
                    {
                        "title": item.get("title", "Nearby Windy Webcam"),
                        "type": "windy" if embed else "link",
                        "embed_url": embed,
                        "source_url": detail or f"https://www.windy.com/-Webcams/webcams?{lat},{lng},11",
                    }
                )
        windy_cache[key] = {
            "expires_at": (now + dt.timedelta(hours=6)).isoformat(),
            "cams": cams,
        }
        time.sleep(0.08)
        return cams
    except requests.RequestException as exc:
        print(f"  [warn] Windy request failed for {key}: {exc}")
        return cached["cams"] if cached else []


def run(seed_path: Path, out_path: Path, skip_youtube: bool = False) -> None:
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    locations = seed.get("locations", [])
    cache = load_cache(CACHE_PATH)
    windy_cache = load_cache(WINDY_CACHE_PATH)
    windy_key = os.environ.get("WINDY_API_KEY", "").strip()

    session = requests.Session()
    enriched: list[dict[str, Any]] = []

    print(f"Fetching MET Norway conditions for {len(locations)} mountains (Windy={'on' if windy_key else 'off'})...")
    for idx, loc in enumerate(locations, start=1):
        payload = fetch_met_forecast(
            session,
            float(loc["lat"]),
            float(loc["lng"]),
            int(loc["elevation_m"]),
            cache,
        )
        summary = summarize_met(payload, int(loc["elevation_m"])) if payload else {}
        daily_forecast = summary.pop("daily_forecast", [])

        cams = []
        for cam in loc.get("cams", []):
            resolved = cam if skip_youtube else resolve_youtube_live(session, cam)
            # Remove internal helper key from public JSON
            clean_cam = {k: v for k, v in resolved.items() if k != "youtube_live_url"}
            cams.append(clean_cam)

        if windy_key:
            windy_cams = fetch_windy_cams(session, float(loc["lat"]), float(loc["lng"]), windy_key, windy_cache)
            # Put embeddable Windy cams near the top so users see live players immediately
            if windy_cams:
                cams = windy_cams + cams

        item = {
            "id": loc["id"],
            "name": loc["name"],
            "region": loc["region"],
            "macro_region": loc["macro_region"],
            "country": loc["country"],
            "category": loc["category"],
            "lat": loc["lat"],
            "lng": loc["lng"],
            "elevation_m": loc["elevation_m"],
            "timezone": loc["timezone"],
            "cams": cams,
            "conditions": summary,
            "daily_forecast": daily_forecast,
        }
        enriched.append(item)
        status = summary.get("visibility_status", "Unknown")
        temp = summary.get("temp_c", "?")
        snow = summary.get("snow_24h_cm", "?")
        embed_cnt = sum(1 for c in cams if c.get("embed_url"))
        print(f"  [{idx}/{len(locations)}] {loc['name']}: {temp}C, snow24h={snow}cm, {status}, embeds={embed_cnt}")

    save_cache(CACHE_PATH, cache)
    if windy_key:
        save_cache(WINDY_CACHE_PATH, windy_cache)

    output = {
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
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
