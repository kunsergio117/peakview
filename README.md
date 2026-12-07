# PeakView — Global Mountain Live Cam & Conditions Map

PeakView is a 100% free, zero-server-cost interactive world map displaying live mountain webcams, snowfall, freezing levels, summit cloud cover, and client-side daylight/nighttime indicators for ski resorts and hiking peaks across 64 countries.

## Architecture ($0 Hosting, Zero Home Server Load)
- **Frontend (`/web`)**: Static HTML5 / CSS3 / Vanilla JS + **MapLibre GL JS** using OpenFreeMap Liberty & OpenTopoMap tiles (no map API key required).
- **Data Worker (`/worker`)**: Python 3.12 scripts fetching **MET Norway Locationforecast 2.0** (CC BY 4.0) across a deduplicated weather grid, merging **Windy Webcams API v3** mountain cams, and generating static SEO + AI-ready pages (`Schema.org` JSON-LD, `llms.txt`, `sitemap.xml`).
- **Hosting**: Deployable for $0 on **Cloudflare Pages** (recommended for unlimited bandwidth and AdSense-friendly commercial terms) and **GitHub Pages**.

## Cloudflare Pages Setup ($0, Free `.pages.dev` URL)
1. Open [Cloudflare Dashboard](https://dash.cloudflare.com/) -> **Workers & Pages** -> **Create** -> **Pages** -> **Connect to Git**.
2. Select repository `kunsergio117/peakview` (`main` branch).
3. Configure build settings:
   - **Build command**: `python3 worker/build_seo_pages.py` (automatically reads `CF_PAGES_URL` so `sitemap.xml`, `robots.txt`, `llms.txt`, and canonical tags match your `.pages.dev` domain!)
   - **Build output directory**: `web`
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
