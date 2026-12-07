/* PeakView Frontend Application (Hybrid WebGL + Viewport HTML Pins + Global 64-Country Explorer) */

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

const MAX_HTML_PINS_IN_VIEW = 120;
const MAX_SIDEBAR_RESORTS = 120;

const state = {
  locations: [],
  filtered: [],
  mode: "winter", // 'winter' | 'hike'
  basemap: "liberty", // 'liberty' | 'topo'
  search: "",
  areaType: "", // '' | 'region' | 'country'
  areaValue: "",
  filters: new Set(),
  selectedId: null,
  map: null,
  mapReady: false,
  markers: [],
  forecastCache: new Map()
};

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function getSolarInfo(lat, lng, date = new Date()) {
  const rad = Math.PI / 180;
  const start = new Date(Date.UTC(date.getUTCFullYear(), 0, 0));
  const dayOfYear = Math.floor((date - start) / 86400000);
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
  const ha = (trueSolarMin / 4 - 180) * rad;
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

function formatLocalTime(timezone, lng) {
  if (timezone) {
    try {
      return new Intl.DateTimeFormat("en-US", {
        timeZone: timezone,
        weekday: "short",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false
      }).format(new Date());
    } catch {
      // Fallback below
    }
  }
  const offsetHours = Math.round(Number(lng || 0) / 15);
  const shifted = new Date(Date.now() + offsetHours * 3600000);
  const hh = String(shifted.getUTCHours()).padStart(2, "0");
  const mm = String(shifted.getUTCMinutes()).padStart(2, "0");
  const sign = offsetHours >= 0 ? `+${offsetHours}` : String(offsetHours);
  return `~${hh}:${mm} (UTC${sign})`;
}

function formatRegionCountry(loc) {
  if (!loc.region) return loc.country || "";
  if (loc.country && loc.region.toLowerCase().includes(loc.country.toLowerCase())) {
    return loc.region;
  }
  return loc.country ? `${loc.region}, ${loc.country}` : loc.region;
}

function getPinAppearance(loc) {
  const c = loc.conditions || {};
  if (state.mode === "winter") {
    const snow = Number(c.snow_24h_cm || 0);
    const temp = Number(c.temp_c ?? 5);
    if (snow >= 10) return { color: "#22d3ee", label: `❄ ${snow}cm` };
    if (snow > 0) return { color: "#7dd3fc", label: `❄ ${snow}cm` };
    if (temp <= 0) return { color: "#a5b4fc", label: `❄ ${temp}°` };
    return { color: "#fbbf24", label: `${temp}°` };
  }

  const vis = c.visibility_status || "";
  const cloud = c.cloud_cover_pct ?? "--";
  if (vis === "Clear Views") return { color: "#34d399", label: `☀ ${cloud}%` };
  if (vis === "Partial Clouds") return { color: "#fbbf24", label: `⛅ ${cloud}%` };
  return { color: "#cbd5e1", label: `☁ ${cloud}%` };
}

function visBadgeClass(status) {
  if (status === "Clear Views") return "badge-clear";
  if (status === "Partial Clouds") return "badge-partial";
  return "badge-cloudy";
}

function matchesConditionFilters(loc) {
  const c = loc.conditions || {};
  if (state.filters.has("embed") && !(loc.cams || []).some((cam) => cam.embed_url)) return false;
  if (state.filters.has("clear") && c.visibility_status !== "Clear Views") return false;
  if (state.filters.has("snow") && Number(c.snow_24h_cm || 0) <= 0) return false;
  if (state.filters.has("ski") && !(loc.category || []).includes("ski")) return false;
  if (state.filters.has("hike") && !(loc.category || []).includes("hike")) return false;
  return true;
}

function toGeoJSON(locations) {
  return {
    type: "FeatureCollection",
    features: locations.map((loc) => ({
      type: "Feature",
      geometry: {
        type: "Point",
        coordinates: [loc.lng, loc.lat]
      },
      properties: {
        id: loc.id,
        color: getPinAppearance(loc).color,
        has_embed: (loc.cams || []).some((cam) => Boolean(cam.embed_url)),
        selected: loc.id === state.selectedId
      }
    }))
  };
}

function applyFilters() {
  const q = state.search.trim().toLowerCase();
  state.filtered = state.locations.filter((loc) => {
    if (state.areaType === "region" && loc.macro_region !== state.areaValue) return false;
    if (state.areaType === "country" && loc.country !== state.areaValue) return false;
    if (q) {
      const haystack = `${loc.name} ${loc.region} ${loc.country} ${loc.macro_region}`.toLowerCase();
      if (!haystack.includes(q)) return false;
    }
    return matchesConditionFilters(loc);
  });

  document.getElementById("visible-count").textContent = `${state.filtered.length} peaks`;
  updateAreaBreadcrumb();
  renderSidebar();
  updateWebGLLayer();
  renderViewportMarkers();
}

function updateAreaBreadcrumb() {
  const bar = document.getElementById("area-breadcrumb");
  const label = document.getElementById("selected-area-label");
  if (state.areaType && state.areaValue) {
    bar.classList.remove("hidden");
    label.textContent = `${state.areaValue} (${state.filtered.length})`;
  } else {
    bar.classList.add("hidden");
    label.textContent = "";
  }
}

function selectArea(type, value, panMap = true) {
  state.areaType = type;
  state.areaValue = value;

  const select = document.getElementById("area-select");
  select.value = type && value ? `${type}:${value}` : "";

  applyFilters();

  if (panMap && state.map) {
    if (!type || !value) {
      state.map.flyTo({ center: [12, 28], zoom: 1.6, essential: true });
    } else if (state.filtered.length > 0) {
      const bounds = new maplibregl.LngLatBounds();
      state.filtered.forEach((loc) => bounds.extend([loc.lng, loc.lat]));
      state.map.fitBounds(bounds, { padding: 80, maxZoom: 7.5, duration: 900 });
    }
  }
}

function renderModeUI() {
  const explainer = document.getElementById("mode-explainer");
  const legendEl = document.getElementById("map-legend");

  if (state.mode === "winter") {
    explainer.textContent = "Winter Snow: pins show 24h snowfall & temps (sorted by deepest snow)";
    legendEl.innerHTML = `
      <span class="legend-item"><i class="legend-dot" style="background:#22d3ee"></i>10+ cm Snow</span>
      <span class="legend-item"><i class="legend-dot" style="background:#7dd3fc"></i>Fresh Snow (&lt;10 cm)</span>
      <span class="legend-item"><i class="legend-dot" style="background:#a5b4fc"></i>Cold / Dry (&le;0&deg;C)</span>
      <span class="legend-item"><i class="legend-dot" style="background:#fbbf24"></i>Above 0&deg;C</span>
      <span class="legend-item"><span class="pin-cam-dot"></span>Zoom in for live pin badges</span>
    `;
  } else {
    explainer.textContent = "Hiking & Views: pins show summit view clarity & clouds (sorted by clearest skies)";
    legendEl.innerHTML = `
      <span class="legend-item"><i class="legend-dot" style="background:#34d399"></i>Clear Views (&lt;30% cloud)</span>
      <span class="legend-item"><i class="legend-dot" style="background:#fbbf24"></i>Partial Clouds (30-70%)</span>
      <span class="legend-item"><i class="legend-dot" style="background:#cbd5e1"></i>Cloudy / Fog (&gt;70%)</span>
      <span class="legend-item"><span class="pin-cam-dot"></span>Zoom in for live pin badges</span>
    `;
  }
}

function wireAreaShortcuts(container) {
  container.querySelectorAll("[data-area-type]").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectArea(btn.dataset.areaType, btn.dataset.areaVal, true);
    });
  });
}

function renderSidebar() {
  const listEl = document.getElementById("peak-list");
  const hasSearch = state.search.trim().length > 0;
  const hasArea = Boolean(state.areaType && state.areaValue);
  const hasConditionFilter = state.filters.size > 0;

  if (!hasArea && !hasSearch && !hasConditionFilter) {
    const regionMap = new Map();
    const countryMap = new Map();

    state.locations.forEach((loc) => {
      regionMap.set(loc.macro_region, (regionMap.get(loc.macro_region) || 0) + 1);
      countryMap.set(loc.country, (countryMap.get(loc.country) || 0) + 1);
    });

    const regionCards = [...regionMap.entries()]
      .sort((a, b) => b[1] - a[1])
      .map(([region, count]) => {
        const subset = state.locations.filter((l) => l.macro_region === region);
        const snowy = subset.filter((l) => Number(l.conditions?.snow_24h_cm || 0) > 0).length;
        const clear = subset.filter((l) => l.conditions?.visibility_status === "Clear Views").length;
        const stat = state.mode === "winter" ? `${snowy} getting snow` : `${clear} clear views`;
        return `
          <button type="button" class="area-card" data-area-type="region" data-area-val="${esc(region)}">
            <div>
              <div class="area-card-name">${esc(region)}</div>
              <div class="area-card-sub">${count} mountains &middot; ${stat}</div>
            </div>
            <span>&rsaquo;</span>
          </button>
        `;
      })
      .join("");

    const countryPills = [...countryMap.entries()]
      .sort((a, b) => b[1] - a[1])
      .map(
        ([country, count]) => `
        <button type="button" class="country-pill" data-area-type="country" data-area-val="${esc(country)}">
          ${esc(country)} (${count})
        </button>
      `
      )
      .join("");

    listEl.innerHTML = `
      <div class="group-label">Mountain Regions (${regionMap.size})</div>
      ${regionCards}
      <div class="group-label" style="margin-top:10px;">All Countries (${countryMap.size}) — click to pan</div>
      <div class="country-grid">${countryPills}</div>
    `;

    wireAreaShortcuts(listEl);
    return;
  }

  let areaShortcutsHtml = "";
  if (hasSearch && !hasArea) {
    const q = state.search.trim().toLowerCase();
    const matchingCountries = [...new Set(state.locations.map((l) => l.country))]
      .filter((c) => c.toLowerCase().includes(q));
    const matchingRegions = [...new Set(state.locations.map((l) => l.macro_region))]
      .filter((r) => r.toLowerCase().includes(q));

    if (matchingCountries.length || matchingRegions.length) {
      const pills = [
        ...matchingCountries.slice(0, 8).map((c) => `<button type="button" class="country-pill" data-area-type="country" data-area-val="${esc(c)}">Pan to ${esc(c)}</button>`),
        ...matchingRegions.slice(0, 6).map((r) => `<button type="button" class="country-pill" data-area-type="region" data-area-val="${esc(r)}">Pan to ${esc(r)}</button>`)
      ].join("");
      areaShortcutsHtml = `<div class="group-label">Jump to Area</div><div class="country-grid">${pills}</div>`;
    }
  }

  if (!state.filtered.length) {
    listEl.innerHTML = `${areaShortcutsHtml}<p class="muted" style="padding:12px">No resorts match your current search or filters.</p>`;
    wireAreaShortcuts(listEl);
    return;
  }

  const sorted = [...state.filtered].sort((a, b) => {
    if (state.mode === "winter") {
      return Number(b.conditions?.snow_24h_cm || 0) - Number(a.conditions?.snow_24h_cm || 0);
    }
    return Number(a.conditions?.cloud_cover_pct ?? 100) - Number(b.conditions?.cloud_cover_pct ?? 100);
  });

  const sliced = sorted.slice(0, MAX_SIDEBAR_RESORTS);
  const resortItems = sliced
    .map((loc) => {
      const c = loc.conditions || {};
      const selected = loc.id === state.selectedId ? "selected" : "";
      const hasEmbed = (loc.cams || []).some((cam) => cam.embed_url);
      const camCount = (loc.cams || []).length;
      const metric =
        state.mode === "winter"
          ? `${c.snow_24h_cm ?? 0} cm snow`
          : `${c.visibility_status || "--"} (${c.cloud_cover_pct ?? "--"}% cld)`;
      return `
        <button type="button" class="peak-item ${selected}" data-id="${esc(loc.id)}">
          <span class="peak-item-top">
            <span>${hasEmbed ? "📹 " : ""}${esc(loc.name)}</span>
            <span>${esc(c.temp_c ?? "--")}&deg;C</span>
          </span>
          <span class="peak-item-meta">
            <span>${esc(formatRegionCountry(loc))} (${camCount} cam${camCount === 1 ? "" : "s"})</span>
            <span>${esc(metric)}</span>
          </span>
        </button>
      `;
    })
    .join("");

  const overflowNote =
    sorted.length > MAX_SIDEBAR_RESORTS
      ? `<p class="muted" style="padding:6px 4px">Showing top ${MAX_SIDEBAR_RESORTS} of ${sorted.length}. Use search or zoom in on the map to narrow down.</p>`
      : "";

  listEl.innerHTML = `${areaShortcutsHtml}<div class="group-label">Mountains &amp; Cams (${sorted.length})</div>${resortItems}${overflowNote}`;
  wireAreaShortcuts(listEl);

  listEl.querySelectorAll(".peak-item").forEach((btn) => {
    btn.addEventListener("click", () => selectPeak(btn.dataset.id, true));
  });
}

function clearHtmlMarkers() {
  state.markers.forEach((m) => m.remove());
  state.markers = [];
}

function renderViewportMarkers() {
  if (!state.map) return;
  clearHtmlMarkers();

  const bounds = state.map.getBounds();
  const inView = state.filtered.filter((loc) => bounds.contains([loc.lng, loc.lat]));

  if (inView.length > MAX_HTML_PINS_IN_VIEW) {
    return;
  }

  inView.forEach((loc) => {
    const appearance = getPinAppearance(loc);
    const hasEmbed = (loc.cams || []).some((cam) => cam.embed_url);
    const c = loc.conditions || {};

    const el = document.createElement("button");
    el.type = "button";
    el.className = `resort-pin-wrap${loc.id === state.selectedId ? " selected" : ""}`;
    el.setAttribute("aria-label", `${loc.name} (${appearance.label})`);

    const dotHtml = hasEmbed ? `<span class="pin-cam-dot" title="Live video stream"></span>` : "";
    const tipText =
      state.mode === "winter"
        ? `${loc.name} • ${c.temp_c ?? "--"}°C • ${c.snow_24h_cm ?? 0}cm snow`
        : `${loc.name} • ${c.visibility_status || "--"} (${c.cloud_cover_pct ?? "--"}% cloud)`;

    el.innerHTML = `
      <span class="resort-pin" style="background-color:${appearance.color}">
        ${dotHtml}
        <span>${esc(appearance.label)}</span>
        <span class="pin-tooltip">${esc(tipText)}</span>
      </span>
    `;

    el.addEventListener("click", (e) => {
      e.stopPropagation();
      selectPeak(loc.id, true);
    });

    const marker = new maplibregl.Marker({ element: el, anchor: "bottom" })
      .setLngLat([loc.lng, loc.lat])
      .addTo(state.map);

    state.markers.push(marker);
  });
}

function attachWebGLLayers() {
  const map = state.map;
  if (!map.getSource("peaks")) {
    map.addSource("peaks", {
      type: "geojson",
      data: toGeoJSON(state.filtered)
    });
  }

  if (!map.getLayer("peaks-dots")) {
    map.addLayer({
      id: "peaks-dots",
      type: "circle",
      source: "peaks",
      paint: {
        "circle-radius": [
          "case",
          ["get", "selected"],
          9,
          ["interpolate", ["linear"], ["zoom"], 1, 3.8, 5, 5.8, 9, 7.5]
        ],
        "circle-color": ["get", "color"],
        "circle-stroke-width": ["case", ["get", "selected"], 2.5, 1.2],
        "circle-stroke-color": ["case", ["get", "selected"], "#ffffff", "#0b1220"],
        "circle-opacity": 0.92
      }
    });
  }
}

function updateWebGLLayer() {
  if (!state.map || !state.mapReady) return;
  const source = state.map.getSource("peaks");
  if (source) {
    source.setData(toGeoJSON(state.filtered));
  }
}

function selectPeak(id, fly = false) {
  const loc = state.locations.find((item) => item.id === id);
  if (!loc) return;
  state.selectedId = id;

  const url = new URL(window.location.href);
  url.searchParams.set("peak", id);
  window.history.replaceState({}, "", url);

  if (fly && state.map) {
    state.map.flyTo({ center: [loc.lng, loc.lat], zoom: Math.max(state.map.getZoom(), 8.2), essential: true });
  }

  renderSidebar();
  updateWebGLLayer();
  renderViewportMarkers();
  renderDrawer(loc);
}

async function loadGridForecast(gridKey) {
  if (!gridKey) return [];
  if (state.forecastCache.has(gridKey)) {
    return state.forecastCache.get(gridKey);
  }
  try {
    const resp = await fetch(`./data/forecasts/${encodeURIComponent(gridKey)}.json`);
    if (!resp.ok) return [];
    const data = await resp.json();
    state.forecastCache.set(gridKey, data);
    return data;
  } catch {
    return [];
  }
}

function renderDrawer(loc) {
  const drawer = document.getElementById("detail-drawer");
  const c = loc.conditions || {};
  const solar = getSolarInfo(loc.lat, loc.lng);
  const localTime = formatLocalTime(loc.timezone, loc.lng);
  const vis = c.visibility_status || "Unknown";
  const elevFt = Math.round(loc.elevation_m * 3.28084);

  document.getElementById("drawer-title").textContent = loc.name;
  document.getElementById("drawer-subtitle").textContent = `${formatRegionCountry(loc)} • ${localTime}`;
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
          <span class="muted">Official resort or park webcam portal</span>
          <a class="btn-primary" href="${esc(cam.source_url)}" target="_blank" rel="noopener">Open Live Webcam &rarr;</a>
        </div>
      `;
    })
    .join("");

  const windyNearbyUrl = `https://www.windy.com/-Webcams/webcams?${loc.lat},${loc.lng},11`;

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
      <div class="outlook-list" id="drawer-outlook"><p class="muted">Loading 7-day forecast...</p></div>
    </div>

    <a class="btn-primary" href="./cam/${esc(loc.id)}/index.html">Open Full Peak Report &amp; Forecast &rarr;</a>
  `;

  drawer.classList.remove("hidden");

  loadGridForecast(loc.grid_key).then((days) => {
    if (state.selectedId !== loc.id) return;
    const outlookEl = document.getElementById("drawer-outlook");
    if (!outlookEl) return;
    if (!days.length) {
      outlookEl.innerHTML = `<p class="muted">7-day outlook unavailable.</p>`;
      return;
    }
    outlookEl.innerHTML = days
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
  });
}

function initMap() {
  const map = new maplibregl.Map({
    container: "map",
    style: LIBERTY_STYLE,
    center: [12, 28],
    zoom: 1.6
  });

  map.addControl(new maplibregl.NavigationControl(), "top-right");

  map.on("style.load", () => {
    state.mapReady = true;
    attachWebGLLayers();
    updateWebGLLayer();
    renderViewportMarkers();
  });

  map.on("moveend", () => {
    renderViewportMarkers();
  });

  map.on("click", "peaks-dots", (e) => {
    const feature = e.features?.[0];
    if (feature) {
      selectPeak(feature.properties.id, true);
    }
  });

  map.on("mouseenter", "peaks-dots", () => {
    map.getCanvas().style.cursor = "pointer";
  });
  map.on("mouseleave", "peaks-dots", () => {
    map.getCanvas().style.cursor = "";
  });

  state.map = map;
}

function populateAreaDropdown() {
  const select = document.getElementById("area-select");
  const countries = [...new Set(state.locations.map((l) => l.country))].sort();
  const regions = [...new Set(state.locations.map((l) => l.macro_region))].sort();

  const regionGroup = document.createElement("optgroup");
  regionGroup.label = "Mountain Regions";
  regions.forEach((r) => {
    const count = state.locations.filter((l) => l.macro_region === r).length;
    const opt = document.createElement("option");
    opt.value = `region:${r}`;
    opt.textContent = `${r} (${count})`;
    regionGroup.appendChild(opt);
  });

  const countryGroup = document.createElement("optgroup");
  countryGroup.label = "Countries";
  countries.forEach((c) => {
    const count = state.locations.filter((l) => l.country === c).length;
    const opt = document.createElement("option");
    opt.value = `country:${c}`;
    opt.textContent = `${c} (${count})`;
    countryGroup.appendChild(opt);
  });

  select.appendChild(regionGroup);
  select.appendChild(countryGroup);
}

function wireEvents() {
  document.getElementById("btn-mode-winter").addEventListener("click", () => {
    state.mode = "winter";
    document.getElementById("btn-mode-winter").classList.add("active");
    document.getElementById("btn-mode-hike").classList.remove("active");
    renderModeUI();
    applyFilters();
  });

  document.getElementById("btn-mode-hike").addEventListener("click", () => {
    state.mode = "hike";
    document.getElementById("btn-mode-hike").classList.add("active");
    document.getElementById("btn-mode-winter").classList.remove("active");
    renderModeUI();
    applyFilters();
  });

  document.getElementById("btn-world-view").addEventListener("click", () => {
    selectArea("", "", true);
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

  document.getElementById("area-select").addEventListener("change", (e) => {
    const val = e.target.value;
    if (!val) {
      selectArea("", "", true);
      return;
    }
    const idx = val.indexOf(":");
    selectArea(val.slice(0, idx), val.slice(idx + 1), true);
  });

  document.getElementById("btn-back-areas").addEventListener("click", () => {
    selectArea("", "", true);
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
  renderModeUI();
  wireEvents();
  initMap();

  if (window.innerWidth <= 900) {
    document.getElementById("sidebar-panel").classList.add("hidden");
    document.getElementById("btn-expand-sidebar").classList.remove("hidden");
  }

  try {
    const cacheKey = Math.floor(Date.now() / 300000);
    const resp = await fetch(`./data/mountains.json?t=${cacheKey}`, { cache: "no-store" });
    const data = await resp.json();
    state.locations = data.locations || [];

    if (data.generated_at) {
      document.getElementById("data-updated").textContent =
        `Updated ${new Date(data.generated_at).toLocaleString()}`;
    }

    populateAreaDropdown();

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
