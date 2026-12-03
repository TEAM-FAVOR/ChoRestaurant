(function () {
  const panel = document.querySelector("[data-tracking-map]");
  if (!panel || typeof window.L === "undefined") return;

  const deliveryId = panel.dataset.deliveryId;
  const mode = panel.dataset.mode;
  const statusUrl = panel.dataset.statusUrl;
  const locationUrl = panel.dataset.locationUrl;
  const detailUrl = panel.dataset.detailUrl;
  const trackUrl = panel.dataset.trackUrl;
  const geoapifyKey = (panel.dataset.geoapifyKey || "").trim();
  const fallbackUrl = mode === "rider" ? detailUrl : trackUrl;
  const rawRestLat = Number(panel.dataset.restaurantLat);
  const rawRestLng = Number(panel.dataset.restaurantLng);
  const restaurant = {
    lat: Number.isFinite(rawRestLat) && panel.dataset.restaurantLat ? rawRestLat : 4.9016,
    lng: Number.isFinite(rawRestLng) && panel.dataset.restaurantLng ? rawRestLng : -1.7831,
  };

  const map = L.map("delivery-map", { zoomControl: true }).setView([restaurant.lat, restaurant.lng], 13);

  const isRetina = window.devicePixelRatio > 1;
  const CARTO_URLS = {
    light: "https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png",
    dark: "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
  };
  const GEOAPIFY_URLS = geoapifyKey
    ? {
        light: `https://maps.geoapify.com/v1/tile/osm-bright-smooth/{z}/{x}/{y}${isRetina ? "@2x" : ""}.png?apiKey=${encodeURIComponent(geoapifyKey)}`,
        dark: `https://maps.geoapify.com/v1/tile/dark-matter-brown/{z}/{x}/{y}${isRetina ? "@2x" : ""}.png?apiKey=${encodeURIComponent(geoapifyKey)}`,
      }
    : null;

  let tileLayer = null;
  function applyMapTheme() {
    const isDark = document.documentElement.dataset.theme === "dark";
    const urls = GEOAPIFY_URLS || CARTO_URLS;
    const nextUrl = isDark ? urls.dark : urls.light;
    if (tileLayer && tileLayer._url === nextUrl) return;
    if (tileLayer) map.removeLayer(tileLayer);
    tileLayer = L.tileLayer(nextUrl, {
      subdomains: GEOAPIFY_URLS ? "abc" : "abcd",
      maxZoom: 20,
      attribution: GEOAPIFY_URLS
        ? 'Powered by <a href="https://www.geoapify.com/" target="_blank">Geoapify</a> | &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        : '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a>',
    }).addTo(map);
  }

  applyMapTheme();
  if (typeof MutationObserver !== "undefined") {
    new MutationObserver(applyMapTheme).observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
  }

  function makePin(kind, label) {
    return L.divIcon({
      className: "",
      html: `<div class="cho-pin ${kind}" title="${label}">${kind === "kitchen" ? "🍳" : kind === "rider" ? "🛵" : "📍"}</div>`,
      iconSize: [36, 36],
      iconAnchor: [18, 18],
      popupAnchor: [0, -18],
    });
  }

  const restaurantMarker = L.marker([restaurant.lat, restaurant.lng], {
    icon: makePin("kitchen", "Cho Restaurant"),
  }).addTo(map);
  restaurantMarker.bindPopup("<strong>Cho Restaurant</strong><br>Kitchen dispatch origin");

  let riderMarker = null;
  let destinationMarker = null;
  let routeLine = null;
  let socket = null;
  let currentStatus = panel.dataset.deliveryStatus || "";
  let watchId = null;

  function number(value) {
    if (value === "" || value === null || typeof value === "undefined") return null;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }

  function cookie(name) {
    const parts = document.cookie ? document.cookie.split("; ") : [];
    for (const part of parts) {
      if (part.startsWith(name + "=")) return decodeURIComponent(part.slice(name.length + 1));
    }
    return "";
  }

  function setLiveBadge(text) {
    const el = panel.querySelector("[data-live-state]");
    if (el) el.textContent = text;
  }

  function touchSync() {
    const el = panel.querySelector("[data-last-sync]");
    if (!el) return;
    const now = new Date();
    el.textContent = "Updated " + now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }

  async function postJSON(url, body) {
    const response = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": cookie("csrftoken"),
      },
      body: JSON.stringify(body || {}),
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || data.message || "Request failed");
    }
    return response.json();
  }

  async function getJSON(url) {
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    if (!response.ok) return null;
    return response.json();
  }

  function updateStatus(status) {
    currentStatus = status;
    const badge = panel.querySelector("[data-status-badge]");
    if (badge) {
      badge.textContent = status
        .replaceAll("_", " ")
        .toLowerCase()
        .replace(/\b\w/g, (c) => c.toUpperCase());
      badge.className = "status status-" + status.toLowerCase();
    }
  }

  function updateEta(value) {
    const node = panel.querySelector("[data-eta]");
    if (!node) return;
    node.textContent = value ? value + " min" : "—";
  }

  function fitAllMarkers() {
    const pts = [[restaurant.lat, restaurant.lng]];
    if (riderMarker) pts.push([riderMarker.getLatLng().lat, riderMarker.getLatLng().lng]);
    if (destinationMarker) pts.push([destinationMarker.getLatLng().lat, destinationMarker.getLatLng().lng]);
    if (pts.length > 1) {
      map.fitBounds(L.latLngBounds(pts), { padding: [48, 48], maxZoom: 15 });
    } else {
      map.setView([restaurant.lat, restaurant.lng], 13);
    }
  }

  function updateRider(lat, lng) {
    const latitude = number(lat);
    const longitude = number(lng);
    if (latitude === null || longitude === null) return;
    const position = [latitude, longitude];
    if (riderMarker) {
      riderMarker.setLatLng(position);
    } else {
      riderMarker = L.marker(position, { icon: makePin("rider", "Delivery Rider") }).addTo(map);
      riderMarker.bindPopup("<strong>Rider live GPS</strong>");
    }
    drawRoute();
  }

  function updateDestination(lat, lng) {
    const latitude = number(lat);
    const longitude = number(lng);
    if (latitude === null || longitude === null) return;
    panel.dataset.destinationLat = String(latitude);
    panel.dataset.destinationLng = String(longitude);
    const addr = panel.dataset.destinationAddress || "Delivery destination";
    if (!destinationMarker) {
      destinationMarker = L.marker([latitude, longitude], {
        icon: makePin("dest", "Destination"),
      }).addTo(map);
      destinationMarker.bindPopup("<strong>Destination</strong><br>" + addr);
    } else {
      destinationMarker.setLatLng([latitude, longitude]);
    }
    drawRoute();
  }

  async function geocodeDestinationIfMissing() {
    if (destinationMarker || !geoapifyKey) return;
    const rawAddress = (panel.dataset.destinationAddress || "").trim();
    if (!rawAddress) return;
    const cleaned = rawAddress
      .replace(/,?\s*Greater\s+(Accra|Takoradi)/gi, ", Western Region")
      .trim();
    try {
      const url = `https://api.geoapify.com/v1/geocode/search?text=${encodeURIComponent(cleaned)}&filter=countrycode:gh&bias=proximity:${restaurant.lng},${restaurant.lat}&limit=1&format=json&apiKey=${encodeURIComponent(geoapifyKey)}`;
      const res = await fetch(url);
      if (!res.ok) return;
      const json = await res.json();
      const first = json?.results?.[0];
      if (first && typeof first.lat === "number" && typeof first.lon === "number") {
        updateDestination(first.lat, first.lon);
      }
    } catch (_) {
      // Ignore network/offline geocode failures cleanly
    }
  }

  function renderPolyline(coords, isRealRoad) {
    if (routeLine) map.removeLayer(routeLine);
    routeLine = L.polyline(coords, {
      color: "#A87950",
      weight: isRealRoad ? 4.5 : 3,
      opacity: 0.92,
      dashArray: isRealRoad ? null : "8 8",
    }).addTo(map);
    fitAllMarkers();
  }

  let lastRouteKey = "";
  async function drawRoute() {
    const startLat = riderMarker ? riderMarker.getLatLng().lat : restaurant.lat;
    const startLng = riderMarker ? riderMarker.getLatLng().lng : restaurant.lng;
    const endLat = destinationMarker ? destinationMarker.getLatLng().lat : null;
    const endLng = destinationMarker ? destinationMarker.getLatLng().lng : null;

    if (endLat === null || endLng === null) {
      fitAllMarkers();
      return;
    }

    const fallbackPoints = [
      [startLat, startLng],
      [endLat, endLng],
    ];
    const key = `${startLat.toFixed(4)},${startLng.toFixed(4)}->${endLat.toFixed(4)},${endLng.toFixed(4)}`;
    if (key === lastRouteKey && routeLine) return;
    lastRouteKey = key;

    renderPolyline(fallbackPoints, false);

    // Prefer Geoapify motorcycle routing when API key is configured; else OSRM
    try {
      if (geoapifyKey) {
        const gUrl = `https://api.geoapify.com/v1/routing?waypoints=${startLat},${startLng}|${endLat},${endLng}&mode=motorcycle&apiKey=${encodeURIComponent(geoapifyKey)}`;
        const res = await fetch(gUrl);
        if (res.ok) {
          const json = await res.json();
          const feature = json?.features?.[0];
          const rawCoords = feature?.geometry?.coordinates;
          const flatCoords =
            feature?.geometry?.type === "MultiLineString" && Array.isArray(rawCoords)
              ? rawCoords.flat()
              : rawCoords;
          if (Array.isArray(flatCoords) && flatCoords.length > 1) {
            renderPolyline(
              flatCoords.map(([lng, lat]) => [lat, lng]),
              true
            );
            const seconds = Number(feature?.properties?.time || 0);
            if (seconds > 0) {
              updateEta(Math.max(5, Math.ceil(seconds / 60)));
            }
            return;
          }
        }
      }

      const osrmUrl = `https://router.project-osrm.org/route/v1/driving/${startLng},${startLat};${endLng},${endLat}?overview=full&geometries=geojson`;
      const res = await fetch(osrmUrl);
      if (res.ok) {
        const json = await res.json();
        const coords = json?.routes?.[0]?.geometry?.coordinates;
        if (Array.isArray(coords) && coords.length > 1) {
          renderPolyline(
            coords.map(([lng, lat]) => [lat, lng]),
            true
          );
        }
      }
    } catch (_) {
      // Keep dashed route fallback if offline
    }
  }

  function applySnapshot(data) {
    if (!data) return;
    if (data.status) updateStatus(data.status);
    if (data.eta_minutes !== undefined && data.eta_minutes !== null) updateEta(data.eta_minutes);
    if (data.current_lat || data.current_lng) updateRider(data.current_lat, data.current_lng);
    if (data.destination_lat || data.destination_lng) {
      updateDestination(data.destination_lat, data.destination_lng);
    }
    if (data.rider && data.rider.current_lat) {
      updateRider(data.rider.current_lat, data.rider.current_lng);
    }
    touchSync();
  }

  function handleMessage(data) {
    if (!data) return;
    if (data.type === "status") updateStatus(data.status);
    if (data.type === "eta") updateEta(data.eta_minutes);
    if (data.type === "location") {
      updateRider(data.lat, data.lng);
      if (data.eta_minutes !== undefined) updateEta(data.eta_minutes);
    }
    touchSync();
  }

  function connect() {
    if (!deliveryId || !window.WebSocket) return;
    const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
    const endpoint = scheme + "//" + window.location.host + "/ws/delivery/" + deliveryId + "/";
    try {
      socket = new WebSocket(endpoint);
      socket.onopen = function () {
        setLiveBadge("Live WebSocket");
      };
      socket.onmessage = function (event) {
        try {
          handleMessage(JSON.parse(event.data));
        } catch (error) {
          console.error(error);
        }
      };
      socket.onclose = function () {
        socket = null;
        setLiveBadge("Live Polling");
        window.setTimeout(connect, 5000);
      };
    } catch (error) {
      setLiveBadge("Live Polling");
    }
  }

  function poll() {
    if (!fallbackUrl) return;
    getJSON(fallbackUrl).then(applySnapshot);
  }

  function showGpsError(message) {
    const node = panel.querySelector("[data-gps-error]");
    if (!node) return;
    node.textContent = message;
    node.hidden = false;
  }

  async function shareLocation(position) {
    if (currentStatus !== "IN_TRANSIT") return;
    try {
      const data = await postJSON(locationUrl, {
        latitude: position.coords.latitude,
        longitude: position.coords.longitude,
      });
      updateRider(position.coords.latitude, position.coords.longitude);
      if (data && data.eta_minutes) updateEta(data.eta_minutes);
      const errorNode = panel.querySelector("[data-gps-error]");
      if (errorNode) errorNode.hidden = true;
      touchSync();
    } catch (error) {
      showGpsError(error.message);
    }
  }

  function startGps() {
    if (mode !== "rider" || !locationUrl || !navigator.geolocation || watchId !== null) return;
    watchId = navigator.geolocation.watchPosition(
      shareLocation,
      (error) => showGpsError("Location unavailable: " + error.message),
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 10000 }
    );
  }

  async function updateStatusFromButton(event) {
    const button = event.currentTarget;
    const nextStatus = button.dataset.updateStatus;
    button.disabled = true;
    try {
      const data = await postJSON(statusUrl, { status: nextStatus });
      applySnapshot(data);
      if (nextStatus === "IN_TRANSIT") startGps();
      if (["DELIVERED", "FAILED", "CANCELLED"].includes(nextStatus) && watchId !== null) {
        navigator.geolocation.clearWatch(watchId);
        watchId = null;
      }
    } catch (error) {
      showGpsError(error.message);
      button.disabled = false;
    }
  }

  const recenterBtn = panel.querySelector("[data-recenter-map]");
  if (recenterBtn) {
    recenterBtn.addEventListener("click", fitAllMarkers);
  }

  updateDestination(panel.dataset.destinationLat, panel.dataset.destinationLng);
  updateRider(panel.dataset.riderLat, panel.dataset.riderLng);
  geocodeDestinationIfMissing();
  fitAllMarkers();

  if (mode === "rider" && currentStatus === "IN_TRANSIT") startGps();
  panel.querySelectorAll("[data-update-status]").forEach((button) => {
    button.addEventListener("click", updateStatusFromButton);
  });
  poll();
  window.setInterval(poll, 10000);
  connect();
})();
