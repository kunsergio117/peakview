/* PeakView Frontend Application (MapLibre GL JS + Client-Side Solar & Filtering) */

const LIBERTY_STYLE = "https://tiles.openfreemap.org/styles/liberty";
const TOPO_RASTER_STYLE = {
  version: 8,
  sources: {
    opentopo: {
      type: "raster",
      tiles: ["https://tile.opentopomap.org/{z}/{x}/{y}.png"],
      tileSize: 256,
      maxzoom: 17,
      attribution: "Map data: OpenStreetMap contributors, SRTM | Map style: OpenTopoMap (CC-BY-SA)"
    }
  },
  layers: [
    {
      id: "opentopo-layer",
      type: "raster",
      source: "opentopo"
    }
  ]
};

const state = {
  locations: [],
  filtered: [],
  mode: "winter", // 'winter' | 'hike'
  basemap: "liberty", // 'liberty' | 'topo'
  search: "",
  region: "",
  filters: new Set(),
  selectedId: null,
  map: null,
  mapReady: false
};

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * Compute approximate solar elevation angle (degrees) for a given lat/lng and Date.
 * Used to warn users if a live mountain camera is likely dark at night.
 */
function getSolarInfo(lat, lng, date = new Date()) {
  const rad = Math.PI / 180;
  const start = new Date(Date.UTC(date.getUTCFullYear(), 0, 0));
  const diff = date - start;
  const dayOfYear = Math.floor(diff / 86400000);
  const utcHours = date.getUTCHours() + date.getUTCMinutes() / 60 + date.getUTCSeconds() / 3600;

  const gamma = ((2 * Math.PI) / 365) * (dayOfYear - 1 + (utcHours - 12) / 24);
  const decl =
    0.006918 -
    0.399912 * Math.cos(gamma) +
    0.070257 * Math.sin(gamma) -
    0.006758 * Math.cos(2 * gamma) +
    0.000907 * Math.sin(2 * gamma);
  const eqTime =
    229.18 *
    (0.000075 +
      0.001868 * Math.cos(gamma) -
      0.032077 * Math.sin(gamma) -
      0.014615 * Math.cos(2 * gamma) -
      0.040849 * Math.sin(2 * gamma));

  const trueSolarMin = (utcHours * 60 + eqTime + 4 * lng + 1440) % 1440;
  const hourAngleDeg = trueSolarMin / 4 - 180;
  const ha = hourAngleDeg * rad;
  const latRad = lat * rad;

  const cosZenith =
    Math.sin(latRad) * Math.sin(decl) + Math.cos(latRad) * Math.cos(decl) * Math.cos(ha);
  const zenithRad = Math.acos(Math.min(1, Math.max(-1, cosZenith)));
  const elevationDeg = 90 - zenithRad / rad;

  if (elevationDeg > 6) {
    return { status: "Daylight", badgeClass: "badge-day", elev: Math.round(elevationDeg) };
  }
  if (elevationDeg > -6) {
    return { status: "Twilight", badgeClass: "badge-partial", elev: Math.round(elevationDeg) };
  }
  return { status: "Nighttime (Cam Dark)", badgeClass: "badge-night", elev: Math.round(elevationDeg) };
}

function formatLocalTime(timezone) {
  try {
    return new Intl.DateTimeFormat("en-US", {
      timeZone: timezone,
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false
    }).format(new Date());
  } catch {
    return "Local time unavailable";
  }
}

function getPinColor(loc) {
  const c = loc.conditions || {};
  if (state.mode === "winter") {
    const snow = Number(c.snow_24h_cm || 0);
    const temp = Number(c.temp_c ?? 5);
    if (snow >= 10) return "#06b6d4"; // Heavy powder
    if (snow > 0) return "#38bdf8";   // Fresh snow
    if (temp <= 0) return "#818cf8";  // Cold & dry
    return "#f59e0b";                 // Above freezing
  }
  const vis = c.visibility_status || "";
  if (vis === "Clear Views") return "#10b981";
  if (vis === "Partial Clouds") return "#f59e0b";
  return "#64748b";
}

function visBadgeClass(status) {
  if (status === "Clear Views") return "badge-clear";
  if (status === "Partial Clouds") return "badge-partial";
  return "badge-cloudy";
}

function toGeoJSON(locations) {
  return {
    type: "FeatureCollection",
    features: locations.map((loc) => {
      const c = loc.conditions || {};
      return {
        type: "Feature",
        geometry: {
          type: "Point",
          coordinates: [loc.lng, loc.lat]
        },
        properties: {
          id: loc.id,
          name: loc.name,
          color: getPinColor(loc),
          temp_label: c.temp_c !== undefined ? `${c.temp_c}°` : "",
          has_embed: (loc.cams || []).some((cam) => Boolean(cam.embed_url))
        }
      };
    })
  };
}

function applyFilters() {
  const q = state.search.trim().toLowerCase();
  state.filtered = state.locations.filter((loc) => {
    if (state.region && loc.macro_region !== state.region) return false;
    if (q) {
      const haystack = `${loc.name} ${loc.region} ${loc.country} ${loc.macro_region}`.toLowerCase();
      if (!haystack.includes(q)) return false;
    }
    const c = loc.conditions || {};
    if (state.filters.has("embed") && !(loc.cams || []).some((cam) => cam.embed_url)) return false;
    if (state.filters.has("clear") && c.visibility_status !== "Clear Views") return false;
    if (state.filters.has("snow") && Number(c.snow_24h_cm || 0) <= 0) return false;
    if (state.filters.has("ski") && !(loc.category || []).includes("ski")) return false;
    if (state.filters.has("hike") && !(loc.category || []).includes("hike")) return false;
    return true;
  });

  document.getElementById("visible-count").textContent = `${state.filtered.length} peaks`;
  renderSidebarList();
  updateMapLayer();
}

function renderLegend() {
  const el = document.getElementById("map-legend");
  if (state.mode === "winter") {
    el.innerHTML = `
      <span class="legend-item"><i class="legend-dot" style="background:#06b6d4"></i>10+ cm Snow</span>
      <span class="legend-item"><i class="legend-dot" style="background:#38bdf8"></i>Fresh Snow (&lt;10 cm)</span>
      <span class="legend-item"><i class="legend-dot" style="background:#818cf8"></i>Cold / Dry (&le;0&deg;C)</span>
      <span class="legend-item"><i class="legend-dot" style="background:#f59e0b"></i>Above 0&deg;C</span>
    `;
  } else {
    el.innerHTML = `
      <span class="legend-item"><i class="legend-dot" style="background:#10b981"></i>Clear Views (&lt;30% cloud)</span>
      <span class="legend-item"><i class="legend-dot" style="background:#f59e0b"></i>Partial Clouds (30-70%)</span>
      <span class="legend-item"><i class="legend-dot" style="background:#64748b"></i>Cloudy / Fog (&gt;70%)</span>
    `;
  }
}

function renderSidebarList() {
  const listEl = document.getElementById("peak-list");
  if (!state.filtered.length) {
    listEl.innerHTML = `<p class="muted" style="padding:12px">No mountains match your current filters.</p>`;
    return;
  }

  const sorted = [...state.filtered].sort((a, b) => {
    if (state.mode === "winter") {
      return Number(b.conditions?.snow_24h_cm || 0) - Number(a.conditions?.snow_24h_cm || 0);
    }
    return Number(a.conditions?.cloud_cover_pct ?? 100) - Number(b.conditions?.cloud_cover_pct ?? 100);
  });

  listEl.innerHTML = sorted
    .map((loc) => {
      const c = loc.conditions || {};
      const selected = loc.id === state.selectedId ? "selected" : "";
      const metric =
        state.mode === "winter"
          ? `${c.snow_24h_cm ?? 0} cm snow`
          : `${c.cloud_cover_pct ?? "--"}% cloud`;
      return `
        <button type="button" class="peak-item ${selected}" data-id="${esc(loc.id)}">
          <span class="peak-item-top">
            <span>${esc(loc.name)}</span>
            <span>${esc(c.temp_c ?? "--")}&deg;C</span>
          </span>
          <span class="peak-item-meta">
            <span>${esc(loc.region)}</span>
            <span>${esc(metric)}</span>
          </span>
        </button>
      `;
    })
    .join("");

  listEl.querySelectorAll(".peak-item").forEach((btn) => {
    btn.addEventListener("click", () => selectPeak(btn.dataset.id, true));
  });
}

function selectPeak(id, fly = false) {
  const loc = state.locations.find((item) => item.id === id);
  if (!loc) return;
  state.selectedId = id;

  const url = new URL(window.location.href);
  url.searchParams.set("peak", id);
  window.history.replaceState({}, "", url);

  if (fly && state.map) {
    state.map.flyTo({ center: [loc.lng, loc.lat], zoom: 9.2, essential: true });
  }

  renderSidebarList();
  renderDrawer(loc);
}

function renderDrawer(loc) {
  const drawer = document.getElementById("detail-drawer");
  const c = loc.conditions || {};
  const solar = getSolarInfo(loc.lat, loc.lng);
  const localTime = formatLocalTime(loc.timezone);
  const vis = c.visibility_status || "Unknown";
  const elevFt = Math.round(loc.elevation_m * 3.28084);

  document.getElementById("drawer-title").textContent = loc.name;
  document.getElementById("drawer-subtitle").textContent = `${loc.region}, ${loc.country} • ${localTime}`;
  document.getElementById("drawer-badges").innerHTML = `
    <span class="badge ${visBadgeClass(vis)}">${esc(vis)}</span>
    <span class="badge ${solar.badgeClass}">${esc(solar.status)}</span>
    <span class="badge badge-neutral">${esc(loc.elevation_m)} m (${elevFt.toLocaleString()} ft)</span>
  `;

  const camsHtml = (loc.cams || [])
    .map((cam) => {
      if (cam.embed_url) {
        return `
          <div class="cam-box">
            <strong>${esc(cam.title)}</strong>
            <div class="cam-frame-wrap">
              <iframe src="${esc(cam.embed_url)}" title="${esc(cam.title)}" allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen loading="lazy"></iframe>
            </div>
            ${cam.source_url ? `<a class="btn-secondary" href="${esc(cam.source_url)}" target="_blank" rel="noopener">Open Official Stream &rarr;</a>` : ""}
          </div>
        `;
      }
      return `
        <div class="cam-box">
          <strong>${esc(cam.title)}</strong>
          <span class="muted">Official webcam portal (hotlink-safe direct link)</span>
          <a class="btn-primary" href="${esc(cam.source_url)}" target="_blank" rel="noopener">Open Live Webcam &rarr;</a>
        </div>
      `;
    })
    .join("");

  const windyNearbyUrl = `https://www.windy.com/-Webcams/webcams?${loc.lat},${loc.lng},11`;

  const outlookHtml = (loc.daily_forecast || [])
    .slice(0, 7)
    .map(
      (d) => `
      <div class="outlook-row">
        <span>${esc(d.date)}</span>
        <span>${esc(d.temp_min_c)}&deg; / ${esc(d.temp_max_c)}&deg;C</span>
        <span>${esc(d.snow_cm)} cm</span>
        <span>${esc(d.cloud_avg_pct)}% cld</span>
      </div>
    `
    )
    .join("");

  document.getElementById("drawer-content").innerHTML = `
    ${camsHtml}
    <a class="btn-secondary" href="${esc(windyNearbyUrl)}" target="_blank" rel="noopener">Explore Nearby Cams on Windy &rarr;</a>

    <div class="metrics-grid">
      <div class="metric-box"><span class="metric-label">Summit Temp</span><strong class="metric-val">${esc(c.temp_c ?? "--")}&deg;C</strong></div>
      <div class="metric-box"><span class="metric-label">24h Est. Snow</span><strong class="metric-val">${esc(c.snow_24h_cm ?? "--")} cm</strong></div>
      <div class="metric-box"><span class="metric-label">Cloud Cover</span><strong class="metric-val">${esc(c.cloud_cover_pct ?? "--")}%</strong></div>
      <div class="metric-box"><span class="metric-label">Wind Speed</span><strong class="metric-val">${esc(c.wind_kmh ?? "--")} km/h</strong></div>
      <div class="metric-box"><span class="metric-label">Freezing Level</span><strong class="metric-val">${esc(c.freezing_level_m ?? "--")} m</strong></div>
      <div class="metric-box"><span class="metric-label">Humidity</span><strong class="metric-val">${esc(c.humidity_pct ?? "--")}%</strong></div>
    </div>

    <div>
      <h3 style="margin:0 0 8px;font-size:0.9rem;">7-Day Summit Outlook</h3>
      <div class="outlook-list">${outlookHtml || '<p class="muted">Outlook unavailable.</p>'}</div>
    </div>

    <a class="btn-primary" href="./cam/${esc(loc.id)}/index.html">Open Full Peak Report &amp; Forecast &rarr;</a>
  `;

  drawer.classList.remove("hidden");
}

function attachMapLayers() {
  const map = state.map;
  if (!map.getSource("peaks")) {
    map.addSource("peaks", {
      type: "geojson",
      data: toGeoJSON(state.filtered)
    });
  }

  if (!map.getLayer("peaks-halo")) {
    map.addLayer({
      id: "peaks-halo",
      type: "circle",
      source: "peaks",
      paint: {
        "circle-radius": ["case", ["get", "has_embed"], 12, 9],
        "circle-color": ["get", "color"],
        "circle-opacity": 0.25
      }
    });
  }

  if (!map.getLayer("peaks-circle")) {
    map.addLayer({
      id: "peaks-circle",
      type: "circle",
      source: "peaks",
      paint: {
        "circle-radius": ["case", ["get", "has_embed"], 7.5, 6],
        "circle-color": ["get", "color"],
        "circle-stroke-width": 2,
        "circle-stroke-color": "#0b1220"
      }
    });
  }

  if (!map.getLayer("peaks-label")) {
    map.addLayer({
      id: "peaks-label",
      type: "symbol",
      source: "peaks",
      layout: {
        "text-field": ["concat", ["get", "name"], " ", ["get", "temp_label"]],
        "text-size": 11,
        "text-offset": [0, 1.3],
        "text-anchor": "top",
        "text-optional": true
      },
      paint: {
        "text-color": state.basemap === "liberty" ? "#0f172a" : "#0f172a",
        "text-halo-color": "#ffffff",
        "text-halo-width": 1.5
      }
    });
  }
}

function updateMapLayer() {
  if (!state.map || !state.mapReady) return;
  const source = state.map.getSource("peaks");
  if (source) {
    source.setData(toGeoJSON(state.filtered));
  }
}

function initMap() {
  const map = new maplibregl.Map({
    container: "map",
    style: LIBERTY_STYLE,
    center: [12, 30],
    zoom: 1.7
  });

  map.addControl(new maplibregl.NavigationControl(), "top-right");

  map.on("style.load", () => {
    state.mapReady = true;
    attachMapLayers();
    updateMapLayer();
  });

  map.on("click", "peaks-circle", (e) => {
    const feature = e.features?.[0];
    if (feature) {
      selectPeak(feature.properties.id, true);
    }
  });

  map.on("mouseenter", "peaks-circle", () => {
    map.getCanvas().style.cursor = "pointer";
  });
  map.on("mouseleave", "peaks-circle", () => {
    map.getCanvas().style.cursor = "";
  });

  state.map = map;
}

function wireEvents() {
  document.getElementById("btn-mode-winter").addEventListener("click", () => {
    state.mode = "winter";
    document.getElementById("btn-mode-winter").classList.add("active");
    document.getElementById("btn-mode-hike").classList.remove("active");
    renderLegend();
    applyFilters();
  });

  document.getElementById("btn-mode-hike").addEventListener("click", () => {
    state.mode = "hike";
    document.getElementById("btn-mode-hike").classList.add("active");
    document.getElementById("btn-mode-winter").classList.remove("active");
    renderLegend();
    applyFilters();
  });

  document.getElementById("btn-basemap").addEventListener("click", (e) => {
    state.basemap = state.basemap === "liberty" ? "topo" : "liberty";
    e.currentTarget.classList.toggle("active", state.basemap === "topo");
    state.mapReady = false;
    state.map.setStyle(state.basemap === "liberty" ? LIBERTY_STYLE : TOPO_RASTER_STYLE);
  });

  document.getElementById("search-input").addEventListener("input", (e) => {
    state.search = e.target.value;
    applyFilters();
  });

  document.getElementById("search-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && state.filtered.length > 0) {
      selectPeak(state.filtered[0].id, true);
    }
  });

  document.getElementById("region-select").addEventListener("change", (e) => {
    state.region = e.target.value;
    applyFilters();
    if (state.filtered.length > 0 && state.map) {
      const bounds = new maplibregl.LngLatBounds();
      state.filtered.forEach((loc) => bounds.extend([loc.lng, loc.lat]));
      state.map.fitBounds(bounds, { padding: 70, maxZoom: 7 });
    }
  });

  document.querySelectorAll(".filter-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const key = chip.dataset.filter;
      if (state.filters.has(key)) {
        state.filters.delete(key);
        chip.classList.remove("active");
      } else {
        state.filters.add(key);
        chip.classList.add("active");
      }
      applyFilters();
    });
  });

  document.getElementById("btn-close-drawer").addEventListener("click", () => {
    document.getElementById("detail-drawer").classList.add("hidden");
  });

  document.getElementById("btn-toggle-sidebar").addEventListener("click", () => {
    document.getElementById("sidebar-panel").classList.add("hidden");
    document.getElementById("btn-expand-sidebar").classList.remove("hidden");
    state.map?.resize();
  });

  document.getElementById("btn-expand-sidebar").addEventListener("click", () => {
    document.getElementById("sidebar-panel").classList.remove("hidden");
    document.getElementById("btn-expand-sidebar").classList.add("hidden");
    state.map?.resize();
  });
}

async function bootstrap() {
  renderLegend();
  wireEvents();
  initMap();

  try {
    const resp = await fetch("./data/mountains.json", { cache: "no-store" });
    const data = await resp.json();
    state.locations = data.locations || [];

    if (data.generated_at) {
      document.getElementById("data-updated").textContent =
        `Updated ${new Date(data.generated_at).toLocaleString()}`;
    }

    const regions = [...new Set(state.locations.map((l) => l.macro_region))].sort();
    const select = document.getElementById("region-select");
    regions.forEach((r) => {
      const opt = document.createElement("option");
      opt.value = r;
      opt.textContent = r;
      select.appendChild(opt);
    });

    const params = new URLSearchParams(window.location.search);
    const modeParam = params.get("mode");
    if (modeParam === "hike") {
      document.getElementById("btn-mode-hike").click();
    } else {
      applyFilters();
    }

    const peakParam = params.get("peak");
    if (peakParam) {
      selectPeak(peakParam, true);
    }
  } catch (err) {
    document.getElementById("data-updated").textContent = "Failed to load weather data.";
    console.error(err);
  }
}

bootstrap();
