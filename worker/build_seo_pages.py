"""Static Programmatic SEO Page Generator for PeakView.

Reads web/data/mountains.json and outputs clean, fast, AdSense-ready static HTML
pages for every mountain (/cam/<id>/index.html), every macro-region
(/region/<slug>/index.html), a browsable directory (/directory/index.html),
plus sitemap.xml and robots.txt.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA = ROOT_DIR / "web" / "data" / "mountains.json"
DEFAULT_WEB = ROOT_DIR / "web"


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "region"


def esc(val: Any) -> str:
    return html.escape(str(val), quote=True)


def vis_badge_class(status: str) -> str:
    if status == "Clear Views":
        return "badge-clear"
    if status == "Partial Clouds":
        return "badge-partial"
    return "badge-cloudy"


def render_page(
    title: str,
    description: str,
    canonical_path: str,
    base_url: str,
    body: str,
    depth: int = 2,
    json_ld: dict[str, Any] | None = None,
) -> str:
    prefix = "../" * depth
    canonical = f"{base_url.rstrip('/')}{canonical_path}" if base_url else ""
    canonical_tag = f'<link rel="canonical" href="{esc(canonical)}">' if canonical else ""
    ld_tag = (
        f'<script type="application/ld+json">{json.dumps(json_ld, ensure_ascii=False)}</script>'
        if json_ld
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(description)}">
  {canonical_tag}
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(description)}">
  <meta property="og:type" content="website">
  {ld_tag}
  <link rel="stylesheet" href="{prefix}styles.css?v=8">
</head>
<body class="seo-body">
  <header class="seo-header">
    <div class="seo-container seo-nav">
      <a class="brand-link" href="{prefix}index.html">
        <span class="brand-mark">&#9968;</span>
        <span>PeakView</span>
      </a>
      <nav class="seo-nav-links">
        <a href="{prefix}index.html">Live Map</a>
        <a href="{prefix}directory/index.html">All Mountains &amp; Regions</a>
      </nav>
    </div>
  </header>

  <main class="seo-container seo-main">
    {body}
  </main>

  <footer class="seo-footer">
    <div class="seo-container">
      <p>PeakView Global Mountain Live Cam &amp; Conditions Map &middot; Weather data by <a href="https://api.met.no/" target="_blank" rel="noopener">MET Norway</a> (CC BY 4.0).</p>
    </div>
  </footer>
</body>
</html>
"""


def build_peak_page(
    loc: dict[str, Any],
    nearby: list[dict[str, Any]],
    generated_at: str,
    base_url: str,
    daily_override: list[dict[str, Any]] | None = None,
) -> str:
    cond = loc.get("conditions", {})
    cams = loc.get("cams", [])
    daily = daily_override if daily_override is not None else loc.get("daily_forecast", [])
    vis = cond.get("visibility_status", "Unknown")
    temp = cond.get("temp_c", "--")
    snow = cond.get("snow_24h_cm", "--")
    wind = cond.get("wind_kmh", "--")
    cloud = cond.get("cloud_cover_pct", "--")
    freeze = cond.get("freezing_level_m", "--")
    tz_label = loc.get("timezone") or f"UTC{round(float(loc['lng']) / 15):+d}"
    region_slug = slugify(loc["macro_region"])

    cam_blocks = []
    for cam in cams:
        title = esc(cam.get("title", "Live Camera"))
        embed = cam.get("embed_url")
        source = cam.get("source_url")
        if embed:
            cam_blocks.append(
                f"""<div class="seo-cam-card">
                  <h3>{title}</h3>
                  <div class="cam-frame-wrap">
                    <iframe src="{esc(embed)}" title="{title}" allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen loading="lazy"></iframe>
                  </div>
                  {f'<p class="cam-source-row"><a class="btn-secondary" href="{esc(source)}" target="_blank" rel="noopener">Open Official Source &rarr;</a></p>' if source else ''}
                </div>"""
            )
        elif source:
            cam_blocks.append(
                f"""<div class="seo-cam-card">
                  <h3>{title}</h3>
                  <p class="muted">Official resort or park webcam portal (opens directly on provider site).</p>
                  <a class="btn-primary" href="{esc(source)}" target="_blank" rel="noopener">Open Live Webcam &rarr;</a>
                </div>"""
            )

    cams_html = "\n".join(cam_blocks) or "<p class='muted'>No webcam link configured yet.</p>"

    forecast_rows = ""
    for day in daily:
        forecast_rows += (
            f"<tr>"
            f"<td>{esc(day['date'])}</td>"
            f"<td>{esc(day['temp_min_c'])}&deg;C / {esc(day['temp_max_c'])}&deg;C</td>"
            f"<td>{esc(day['snow_cm'])} cm</td>"
            f"<td>{esc(day['precip_mm'])} mm</td>"
            f"<td>{esc(day['cloud_avg_pct'])}%</td>"
            f"</tr>"
        )

    nearby_cards = "".join(
        f"""<a class="nearby-card" href="../../cam/{esc(n['id'])}/index.html">
          <strong>{esc(n['name'])}</strong>
          <span>{esc(n.get('conditions', {}).get('temp_c', '--'))}&deg;C &middot; {esc(n.get('conditions', {}).get('visibility_status', '--'))}</span>
        </a>"""
        for n in nearby
    )

    body = f"""
    <nav class="breadcrumb">
      <a href="../../index.html">World Map</a> &rsaquo;
      <a href="../../region/{esc(region_slug)}/index.html">{esc(loc['macro_region'])}</a> &rsaquo;
      <span>{esc(loc['name'])}</span>
    </nav>

    <section class="seo-hero">
      <div>
        <div class="pill-row">
          <span class="badge {vis_badge_class(vis)}">{esc(vis)}</span>
          <span class="badge badge-neutral">{esc(loc['elevation_m'])} m</span>
          <span class="badge badge-neutral">{esc(', '.join(loc.get('category', [])))}</span>
        </div>
        <h1>{esc(loc['name'])} Live Cam &amp; Mountain Weather</h1>
        <p class="muted">{esc(loc['region'])}, {esc(loc['country'])} &middot; Updated {esc(generated_at)}</p>
      </div>
      <a class="btn-primary" href="../../index.html?peak={esc(loc['id'])}">View on Interactive Map</a>
    </section>

    <section class="metrics-grid">
      <div class="metric-box"><span class="metric-label">Summit Temp</span><strong class="metric-val">{esc(temp)}&deg;C</strong></div>
      <div class="metric-box"><span class="metric-label">24h Fresh Snow</span><strong class="metric-val">{esc(snow)} cm</strong></div>
      <div class="metric-box"><span class="metric-label">Cloud Cover</span><strong class="metric-val">{esc(cloud)}%</strong></div>
      <div class="metric-box"><span class="metric-label">Wind Speed</span><strong class="metric-val">{esc(wind)} km/h</strong></div>
      <div class="metric-box"><span class="metric-label">Freezing Level</span><strong class="metric-val">{esc(freeze)} m</strong></div>
      <div class="metric-box"><span class="metric-label">Timezone</span><strong class="metric-val">{esc(tz_label)}</strong></div>
    </section>

    <section class="seo-section">
      <h2>Live Camera Feeds</h2>
      {cams_html}
    </section>

    <aside class="ad-slot ad-slot-inline" aria-label="Advertisement slot">
      <span>Ad Slot &middot; Non-intrusive alpine sponsor space</span>
    </aside>

    <section class="seo-section">
      <h2>7-Day Summit Forecast</h2>
      <div class="table-wrap">
        <table class="forecast-table">
          <thead>
            <tr><th>Date</th><th>Min / Max Temp</th><th>Est. Snow</th><th>Precip</th><th>Avg Clouds</th></tr>
          </thead>
          <tbody>{forecast_rows}</tbody>
        </table>
      </div>
    </section>

    <section class="seo-section">
      <h2>Nearby Peaks in {esc(loc['macro_region'])}</h2>
      <div class="nearby-grid">{nearby_cards or '<p class="muted">Explore all regions from the directory.</p>'}</div>
    </section>
    """

    page_url = f"{base_url.rstrip('/')}/cam/{loc['id']}/" if base_url else ""
    json_ld = {
        "@context": "https://schema.org",
        "@type": "TouristAttraction",
        "name": loc["name"],
        "description": f"Live mountain webcams and weather forecast for {loc['name']} ({loc['elevation_m']}m, {loc['region']}, {loc['country']}).",
        "geo": {
            "@type": "GeoCoordinates",
            "latitude": loc["lat"],
            "longitude": loc["lng"],
            "elevation": f"{loc['elevation_m']} m",
        },
    }
    if page_url:
        json_ld["url"] = page_url

    return render_page(
        title=f"{loc['name']} Live Cam, Snow & Visibility Forecast | PeakView",
        description=f"Live webcam links and mountain weather for {loc['name']} ({loc['elevation_m']}m, {loc['region']}): {temp}C, {cloud}% cloud cover, {snow}cm 24h snow.",
        canonical_path=f"/cam/{loc['id']}/",
        base_url=base_url,
        body=body,
        depth=2,
        json_ld=json_ld,
    )


def build_region_page(macro_region: str, peaks: list[dict[str, Any]], generated_at: str, base_url: str) -> str:
    slug = slugify(macro_region)
    rows = ""
    for loc in sorted(peaks, key=lambda x: x["name"]):
        c = loc.get("conditions", {})
        vis = c.get("visibility_status", "Unknown")
        rows += (
            f"<tr>"
            f"<td><a href='../../cam/{esc(loc['id'])}/index.html'><strong>{esc(loc['name'])}</strong></a><br><span class='muted'>{esc(loc['region'])}</span></td>"
            f"<td>{esc(loc['elevation_m'])} m</td>"
            f"<td>{esc(c.get('temp_c', '--'))}&deg;C</td>"
            f"<td>{esc(c.get('snow_24h_cm', '--'))} cm</td>"
            f"<td>{esc(c.get('cloud_cover_pct', '--'))}%</td>"
            f"<td><span class='badge {vis_badge_class(vis)}'>{esc(vis)}</span></td>"
            f"<td><a href='../../index.html?peak={esc(loc['id'])}'>Map &rarr;</a></td>"
            f"</tr>"
        )

    body = f"""
    <nav class="breadcrumb">
      <a href="../../index.html">World Map</a> &rsaquo;
      <a href="../../directory/index.html">Regions</a> &rsaquo;
      <span>{esc(macro_region)}</span>
    </nav>

    <section class="seo-hero">
      <div>
        <h1>{esc(macro_region)} Webcams &amp; Mountain Conditions</h1>
        <p class="muted">{len(peaks)} tracked peaks &amp; ski resorts &middot; Updated {esc(generated_at)}</p>
      </div>
      <a class="btn-primary" href="../../index.html">Open World Map</a>
    </section>

    <section class="seo-section">
      <div class="table-wrap">
        <table class="forecast-table">
          <thead>
            <tr><th>Mountain / Resort</th><th>Elev</th><th>Temp</th><th>24h Snow</th><th>Clouds</th><th>View Clarity</th><th>Map</th></tr>
          </thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
    </section>
    """

    return render_page(
        title=f"{macro_region} Mountain Webcams & Snow Report | PeakView",
        description=f"Live mountain webcams, snowfall, and summit visibility across {macro_region}.",
        canonical_path=f"/region/{slug}/",
        base_url=base_url,
        body=body,
        depth=2,
    )


def build_directory_page(by_region: dict[str, list[dict[str, Any]]], generated_at: str, base_url: str) -> str:
    sections = []
    for macro_region in sorted(by_region.keys()):
        rslug = slugify(macro_region)
        peaks = sorted(by_region[macro_region], key=lambda x: x["name"])
        items = "".join(
            f"""<a class="nearby-card" href="../cam/{esc(p['id'])}/index.html">
              <strong>{esc(p['name'])}</strong>
              <span>{esc(p['elevation_m'])} m &middot; {esc(p.get('conditions', {}).get('temp_c', '--'))}&deg;C &middot; {esc(p.get('conditions', {}).get('visibility_status', '--'))}</span>
            </a>"""
            for p in peaks
        )
        sections.append(
            f"""<section class="seo-section">
              <div class="section-head">
                <h2><a href="../region/{esc(rslug)}/index.html">{esc(macro_region)}</a></h2>
                <span class="muted">{len(peaks)} peaks</span>
              </div>
              <div class="nearby-grid">{items}</div>
            </section>"""
        )

    body = f"""
    <section class="seo-hero">
      <div>
        <h1>Global Mountain Webcams &amp; Conditions Directory</h1>
        <p class="muted">Browse all tracked peaks and ski resorts by region &middot; Updated {esc(generated_at)}</p>
      </div>
      <a class="btn-primary" href="../index.html">Open Interactive Map</a>
    </section>
    {''.join(sections)}
    """

    return render_page(
        title="All Mountains & Regions Directory | PeakView",
        description="Browse global mountain webcams, snow depth, and summit cloud cover forecasts by region.",
        canonical_path="/directory/",
        base_url=base_url,
        body=body,
        depth=1,
    )


def build_all(data_path: Path, web_dir: Path, base_url: str = "") -> None:
    payload = json.loads(data_path.read_text(encoding="utf-8"))
    locations = payload.get("locations", [])
    generated_at = payload.get("generated_at", "")

    by_region: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for loc in locations:
        by_region[loc["macro_region"]].append(loc)

    urls: list[str] = ["/"]

    forecasts_dir = data_path.parent / "forecasts"
    forecast_cache: dict[str, list[dict[str, Any]]] = {}

    for loc in locations:
        nearby = [n for n in by_region[loc["macro_region"]] if n["id"] != loc["id"]][:6]
        gkey = loc.get("grid_key")
        daily = loc.get("daily_forecast")
        if daily is None and gkey:
            if gkey not in forecast_cache:
                fpath = forecasts_dir / f"{gkey}.json"
                forecast_cache[gkey] = json.loads(fpath.read_text(encoding="utf-8")) if fpath.exists() else []
            daily = forecast_cache[gkey]

        out_file = web_dir / "cam" / loc["id"] / "index.html"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(build_peak_page(loc, nearby, generated_at, base_url, daily_override=daily), encoding="utf-8")
        urls.append(f"/cam/{loc['id']}/")

    for macro_region, peaks in by_region.items():
        rslug = slugify(macro_region)
        out_file = web_dir / "region" / rslug / "index.html"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(build_region_page(macro_region, peaks, generated_at, base_url), encoding="utf-8")
        urls.append(f"/region/{rslug}/")

    dir_file = web_dir / "directory" / "index.html"
    dir_file.parent.mkdir(parents=True, exist_ok=True)
    dir_file.write_text(build_directory_page(by_region, generated_at, base_url), encoding="utf-8")
    urls.append("/directory/")

    base = base_url.rstrip("/")
    sitemap_entries = "\n".join(
        f"  <url><loc>{esc(base + u if base else u)}</loc></url>" for u in urls
    )
    (web_dir / "sitemap.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{sitemap_entries}\n</urlset>\n',
        encoding="utf-8",
    )
    sitemap_line = f"Sitemap: {base}/sitemap.xml\n" if base else ""
    (web_dir / "robots.txt").write_text(f"User-agent: *\nAllow: /\n{sitemap_line}", encoding="utf-8")

    # AI-crawler friendly llms.txt index
    countries_count = len({loc["country"] for loc in locations})
    total_embeds = sum(1 for loc in locations for c in loc.get("cams", []) if c.get("embed_url"))
    region_lines = "\n".join(
        f"- [{r}]({base}/region/{slugify(r)}/): {len(peaks)} mountain hubs"
        for r, peaks in sorted(by_region.items(), key=lambda kv: -len(kv[1]))
    )
    llms_txt = f"""# PeakView — Global Mountain Live Cam & Conditions Map

> Free, zero-cost interactive world map tracking {len(locations)} mountain peaks and ski resorts across {countries_count} countries, with {total_embeds} live embedded webcams, 24-hour snowfall estimates, freezing levels, summit cloud cover, and client-side solar daylight indicators.

## Key Pages
- [Interactive World Map]({base}/): MapLibre GL JS map with Winter Snow mode and Hiking & Views mode.
- [Global Mountain Directory]({base}/directory/): Browse all tracked mountains and ski resorts by region.
- [Live Conditions JSON]({base}/data/mountains.json): Structured mountain telemetry and camera feeds.
- [XML Sitemap]({base}/sitemap.xml): Full index of all {len(locations)} mountain pages and {len(by_region)} regional reports.

## Mountain Regions
{region_lines}

## Data Sources & Attribution
- Weather forecasts: MET Norway Locationforecast 2.0 (CC BY 4.0)
- Live webcams: Windy Webcams API v3, YouTube Live, and official resort portals
- Base maps: OpenFreeMap / OpenStreetMap / OpenTopoMap
"""
    (web_dir / "llms.txt").write_text(llms_txt, encoding="utf-8")

    print(f"Built {len(locations)} peak pages, {len(by_region)} region pages, directory, llms.txt, and sitemap.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build static SEO pages for PeakView.")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--web", type=Path, default=DEFAULT_WEB)
    parser.add_argument("--base-url", type=str, default="")
    args = parser.parse_args()
    base_url = (
        args.base_url.strip()
        or os.environ.get("CF_PAGES_URL", "").strip()
        or "https://kunsergio117.github.io/peakview"
    )
    build_all(args.data, args.web, base_url=base_url)


if __name__ == "__main__":
    main()
