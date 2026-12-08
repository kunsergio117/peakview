# PeakView â€” Global Mountain Live Cam & Conditions Map

**[Live Demo](https://kunsergio117.github.io/peakview/)**

PeakView is a 100% free, zero-server-cost interactive world map displaying live mountain webcams, snowfall, freezing levels, summit cloud cover, and client-side daylight/nighttime indicators for ski resorts and hiking peaks across **64 countries**.

---

## How It Was Built & Architecture

- **Static Geospatial Frontend (`web/`):**
  - Built with **HTML5 / CSS3 / Vanilla JavaScript** and **MapLibre GL JS**, consuming OpenFreeMap Liberty & OpenTopoMap vector/raster tiles with zero map API key lock-in.
  - Computes solar daylight/nighttime indicators client-side for responsive map rendering.
- **Automated Python Data Pipeline (`worker/`):**
  - Python 3.12 ETL scripts (`worker/fetch_conditions.py`) query **MET Norway Locationforecast 2.0** (CC BY 4.0) across a deduplicated global mountain weather grid and merge live feeds from the **Windy Webcams API v3**.
  - `worker/build_seo_pages.py` compiles static mountain landing pages along with structured `Schema.org` JSON-LD metadata, `llms.txt`, and `sitemap.xml`.
- **$0 Hosting Architecture:** Pre-built static assets deploy directly to **GitHub Pages** and **Cloudflare Pages** with zero ongoing server compute cost.

---

## Tech Stack

- **Data Pipeline:** Python 3.12, MET Norway Locationforecast 2.0 API, Windy Webcams API v3
- **Frontend & Mapping:** MapLibre GL JS, HTML5, CSS3, Vanilla JS
- **SEO & Discovery:** Automated `Schema.org` JSON-LD, `sitemap.xml`, `llms.txt`

---

## Cloudflare Pages Setup ($0, Free `.pages.dev` URL)

1. Open [Cloudflare Dashboard](https://dash.cloudflare.com/) -> **Workers & Pages** -> **Create** -> **Pages** -> **Connect to Git**.
2. Select repository `kunsergio117/peakview` (`main` branch).
3. Configure build settings:
   - **Build command:** `python3 worker/build_seo_pages.py` (reads `CF_PAGES_URL` so `sitemap.xml`, `robots.txt`, `llms.txt`, and canonical tags match your `.pages.dev` domain)
   - **Build output directory:** `web`
4. Click **Save and Deploy**.

## Local Usage

```bash
pip install -r worker/requirements.txt
python worker/fetch_conditions.py
python worker/build_seo_pages.py
python -m http.server 8080 --directory web
```

## Attribution

- Weather forecast data from [MET Norway Locationforecast 2.0](https://api.met.no/) (CC BY 4.0).
- Live webcams powered by [Windy Webcams API](https://api.windy.com/) & official resort/park portals.
- Map tiles by [OpenFreeMap](https://openfreemap.org/) / [OpenStreetMap](https://www.openstreetmap.org/) / [OpenTopoMap](https://opentopomap.org/).