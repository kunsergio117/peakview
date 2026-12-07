# PeakView — Global Mountain Live Cam & Conditions Map

PeakView is a 100% free, zero-server-cost interactive world map displaying live mountain webcams, snowfall, freezing levels, summit cloud cover, and client-side daylight/nighttime indicators for ski resorts and hiking peaks worldwide.

## Architecture ($0 Hosting, Zero Home Server Load)
- **Frontend (`/web`)**: Static HTML5 / CSS3 / Vanilla JS + **MapLibre GL JS** using OpenFreeMap Liberty & OpenTopoMap tiles (no API key required).
- **Data Worker (`/worker`)**: Python 3.12 scripts fetching **MET Norway Locationforecast 2.0** (CC BY 4.0) with elevation-aware altitude queries and generating static peak/region SEO pages.
- **Automation & Hosting**: Runs every 4 hours on **GitHub Actions** and deploys to **GitHub Pages** for $0 (and can also be connected to **Cloudflare Pages** directly from this repo with build output directory `web`).

## Local Usage
```bash
pip install -r worker/requirements.txt
python worker/fetch_conditions.py
python worker/build_seo_pages.py
python -m http.server 8080 --directory web
```

## Optional Windy Webcams Enrichment
Add a free Windy Webcams API v3 key as a GitHub Repository Secret named `WINDY_API_KEY` to automatically append nearby embeddable webcams for each peak.

## Attribution
- Weather forecast data from [MET Norway Locationforecast 2.0](https://api.met.no/) (CC BY 4.0).
- Map tiles by [OpenFreeMap](https://openfreemap.org/) / [OpenStreetMap](https://www.openstreetmap.org/) / [OpenTopoMap](https://opentopomap.org/).
