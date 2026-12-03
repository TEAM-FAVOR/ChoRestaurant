(function () {
  "use strict";

  function haversineKm(lat1, lng1, lat2, lng2) {
    var R = 6371.0;
    var toRad = function (deg) { return (deg * Math.PI) / 180; };
    var dLat = toRad(lat2 - lat1);
    var dLng = toRad(lng2 - lng1);
    var a =
      Math.sin(dLat / 2) * Math.sin(dLat / 2) +
      Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLng / 2) * Math.sin(dLng / 2);
    return R * (2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a)));
  }

  function makePin(color, label) {
    return L.divIcon({
      className: "cho-pin-icon",
      html:
        '<div style="width:28px;height:28px;border-radius:50% 50% 50% 4px;transform:rotate(-45deg);' +
        "background:" + color + ";border:2.5px solid #fff;box-shadow:0 6px 14px rgba(0,0,0,0.32);" +
        'display:flex;align-items:center;justify-content:center;">' +
        '<span style="transform:rotate(45deg);color:#fff;font:700 11px/1 system-ui;">' + label + "</span></div>",
      iconSize: [28, 28],
      iconAnchor: [14, 28],
    });
  }

  function initPicker(container) {
    if (typeof L === "undefined") return;

    var apiKey = (container.dataset.geoapifyKey || "").trim();
    var originLat = parseFloat(container.dataset.originLat || "4.901600");
    var originLng = parseFloat(container.dataset.originLng || "-1.783100");
    var latInput = document.getElementById(container.dataset.latField || "id_delivery_lat");
    var lngInput = document.getElementById(container.dataset.lngField || "id_delivery_lng");
    var streetInput = document.getElementById(container.dataset.streetField || "id_delivery_line1");
    var cityInput = document.getElementById(container.dataset.cityField || "id_delivery_city");
    var addressSelect = document.getElementById(container.dataset.addressSelect || "id_address_id");
    var gpsBtn = document.querySelector("[data-gps-locate]");
    var readout = document.querySelector("[data-pin-readout]");

    var initLat = latInput && latInput.value ? parseFloat(latInput.value) : originLat;
    var initLng = lngInput && lngInput.value ? parseFloat(lngInput.value) : originLng;
    var hasInitialPin = Boolean(latInput && latInput.value && lngInput && lngInput.value);

    var map = L.map(container, { scrollWheelZoom: false }).setView([initLat, initLng], hasInitialPin ? 15 : 13);

    function tileConfig() {
      var dark = document.documentElement.getAttribute("data-theme") === "dark";
      if (apiKey) {
        var style = dark ? "dark-matter-brown" : "osm-bright-smooth";
        return {
          url: "https://maps.geoapify.com/v1/tile/" + style + "/{z}/{x}/{y}.png?apiKey=" + encodeURIComponent(apiKey),
          attribution: "Powered by Geoapify | &copy; OpenStreetMap",
        };
      }
      var carto = dark ? "dark_all" : "rastertiles/voyager";
      return {
        url: "https://{s}.basemaps.cartocdn.com/" + carto + "/{z}/{x}/{y}{r}.png",
        attribution: "&copy; OpenStreetMap &copy; CARTO",
      };
    }

    var cfg = tileConfig();
    var tileLayer = L.tileLayer(cfg.url, { maxZoom: 19, attribution: cfg.attribution }).addTo(map);

    // Kitchen origin marker (Takoradi)
    L.marker([originLat, originLng], {
      icon: makePin("#513323", "C"),
      title: "Cho Restaurant Kitchen (Takoradi)",
    })
      .addTo(map)
      .bindPopup("<strong>Cho Restaurant Kitchen</strong><br>Takoradi");

    var deliveryMarker = null;

    function updateReadout(lat, lng, note) {
      if (!readout) return;
      var km = haversineKm(originLat, originLng, lat, lng).toFixed(2);
      readout.textContent =
        (note ? note + " · " : "") +
        "Pinned: " + lat.toFixed(5) + ", " + lng.toFixed(5) + " (~" + km + " km from kitchen)";
    }

    async function reverseGeocode(lat, lng, forceFill) {
      if (!apiKey || !streetInput) return;
      if (!forceFill && streetInput.value.trim().length > 0) return;
      try {
        var url =
          "https://api.geoapify.com/v1/geocode/reverse?lat=" +
          encodeURIComponent(lat.toFixed(6)) +
          "&lon=" +
          encodeURIComponent(lng.toFixed(6)) +
          "&format=json&apiKey=" +
          encodeURIComponent(apiKey);
        var res = await fetch(url);
        if (!res.ok) return;
        var data = await res.json();
        var place = (data.results || [])[0];
        if (!place) return;
        var label = place.address_line1 || place.street || place.suburb || place.formatted || "";
        if (label) streetInput.value = label;
        if (cityInput && (place.city || place.town || place.county)) {
          cityInput.value = place.city || place.town || place.county;
        }
      } catch (_) {}
    }

    function setPin(lat, lng, options) {
      options = options || {};
      if (!isFinite(lat) || !isFinite(lng)) return;
      if (!deliveryMarker) {
        deliveryMarker = L.marker([lat, lng], {
          icon: makePin("#2d7a4f", "★"),
          draggable: true,
          title: "Drag to your exact delivery spot",
        }).addTo(map);
        deliveryMarker.on("dragend", function () {
          var pos = deliveryMarker.getLatLng();
          setPin(pos.lat, pos.lng, { switchToCustom: true, reverse: true, recenter: false });
        });
      } else {
        deliveryMarker.setLatLng([lat, lng]);
      }

      if (latInput) latInput.value = lat.toFixed(6);
      if (lngInput) lngInput.value = lng.toFixed(6);

      if (options.switchToCustom && addressSelect && addressSelect.value) {
        addressSelect.value = "";
      }
      if (options.recenter !== false) {
        map.setView([lat, lng], Math.max(map.getZoom(), 15));
      }
      updateReadout(lat, lng, options.note || "");
      if (options.reverse) {
        reverseGeocode(lat, lng, Boolean(options.forceFill));
      }
    }

    if (hasInitialPin) {
      setPin(initLat, initLng, { recenter: false });
    }

    // Click anywhere on the map to drop the delivery pin
    map.on("click", function (e) {
      setPin(e.latlng.lat, e.latlng.lng, { switchToCustom: true, reverse: true, recenter: false });
    });

    // Sync when autocomplete picks a Takoradi suggestion
    if (streetInput) {
      streetInput.addEventListener("cho:place-selected", function (event) {
        var d = event.detail || {};
        if (typeof d.lat === "number" && typeof d.lon === "number") {
          setPin(d.lat, d.lon, { switchToCustom: true, note: d.address_line1 || "Selected" });
        }
      });
    }

    // Sync when user chooses a saved address from dropdown
    if (addressSelect) {
      addressSelect.addEventListener("change", function () {
        var opt = addressSelect.options[addressSelect.selectedIndex];
        if (!opt) return;
        var lat = parseFloat(opt.dataset.lat || "");
        var lng = parseFloat(opt.dataset.lng || "");
        if (isFinite(lat) && isFinite(lng)) {
          setPin(lat, lng, { note: "Saved address" });
        }
      });
    }

    // "Use My Current Location" GPS button
    if (gpsBtn) {
      gpsBtn.addEventListener("click", function () {
        if (!navigator.geolocation) {
          if (readout) readout.textContent = "GPS is not available in this browser — tap the map to drop a pin.";
          return;
        }
        gpsBtn.disabled = true;
        var origText = gpsBtn.textContent;
        gpsBtn.textContent = "Locating…";
        navigator.geolocation.getCurrentPosition(
          function (pos) {
            gpsBtn.disabled = false;
            gpsBtn.textContent = origText;
            setPin(pos.coords.latitude, pos.coords.longitude, {
              switchToCustom: true,
              reverse: true,
              forceFill: true,
              note: "GPS location",
            });
          },
          function () {
            gpsBtn.disabled = false;
            gpsBtn.textContent = origText;
            if (readout) {
              readout.textContent =
                "Location permission denied — click anywhere on the Takoradi map to drop your exact pin.";
            }
          },
          { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
        );
      });
    }

    // Refresh tiles on theme toggle
    new MutationObserver(function () {
      var next = tileConfig();
      tileLayer.setUrl(next.url);
    }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-checkout-map]").forEach(initPicker);
  });
})();
