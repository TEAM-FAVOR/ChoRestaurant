(function () {
  "use strict";

  function dropdownBg() {
    var dark = document.documentElement.getAttribute("data-theme") === "dark";
    return dark ? "#241a15" : "#fffdf9";
  }

  document.querySelectorAll("[data-geoapify-autocomplete]").forEach(function (input) {
    var apiKey = (input.dataset.geoapifyKey || "").trim();
    if (!apiKey) return;

    var cityInput = input.dataset.cityField ? document.getElementById(input.dataset.cityField) : null;
    var stateInput = input.dataset.stateField ? document.getElementById(input.dataset.stateField) : null;
    var latInput = input.dataset.latField ? document.getElementById(input.dataset.latField) : null;
    var lngInput = input.dataset.lngField ? document.getElementById(input.dataset.lngField) : null;
    var biasLat = parseFloat(input.dataset.biasLat || "4.901600");
    var biasLng = parseFloat(input.dataset.biasLng || "-1.783100");
    var radiusMeters = parseInt(input.dataset.radiusMeters || "35000", 10);

    var wrap = input.parentElement;
    wrap.style.position = "relative";

    var list = document.createElement("div");
    list.setAttribute("role", "listbox");
    list.style.cssText =
      "position:absolute;left:0;right:0;top:100%;z-index:220;margin-top:6px;border-radius:14px;" +
      "border:1px solid var(--line);box-shadow:0 18px 40px rgba(31,19,12,0.22);" +
      "overflow:hidden;display:none;";
    wrap.appendChild(list);

    var timer = null;

    function hide() {
      list.style.display = "none";
      list.replaceChildren();
    }

    input.addEventListener("input", function () {
      var q = input.value.trim();
      clearTimeout(timer);
      if (q.length < 3) {
        hide();
        return;
      }
      timer = setTimeout(async function () {
        try {
          var circleFilter =
            "circle:" + biasLng.toFixed(6) + "," + biasLat.toFixed(6) + "," + radiusMeters;
          var proximityBias = "proximity:" + biasLng.toFixed(6) + "," + biasLat.toFixed(6);
          var url =
            "https://api.geoapify.com/v1/geocode/autocomplete?text=" +
            encodeURIComponent(q) +
            "&filter=" +
            encodeURIComponent(circleFilter) +
            "&bias=" +
            encodeURIComponent(proximityBias) +
            "&limit=6&format=json&apiKey=" +
            encodeURIComponent(apiKey);
          var res = await fetch(url);
          if (!res.ok) return;
          var data = await res.json();
          var items = data.results || [];
          list.style.background = dropdownBg();
          list.replaceChildren();

          if (!items.length) {
            var empty = document.createElement("div");
            empty.textContent =
              "No Takoradi street match found — drop the pin on the map below or tap Use My GPS Location.";
            empty.style.cssText =
              "padding:11px 13px;color:var(--muted);font:500 12.5px/1.4 inherit;";
            list.appendChild(empty);
            list.style.display = "block";
            return;
          }

          items.forEach(function (place) {
            var btn = document.createElement("button");
            btn.type = "button";
            btn.textContent = place.formatted || place.address_line1 || "";
            btn.style.cssText =
              "display:block;width:100%;text-align:left;padding:11px 13px;border:0;border-bottom:1px solid var(--line);" +
              "background:transparent;color:var(--text);font:600 13px/1.35 inherit;cursor:pointer;";
            btn.addEventListener("mouseenter", function () {
              btn.style.background = "rgba(168, 121, 80, 0.14)";
            });
            btn.addEventListener("mouseleave", function () {
              btn.style.background = "transparent";
            });
            btn.addEventListener("click", function () {
              input.value = place.address_line1 || place.formatted || input.value;
              if (cityInput && (place.city || place.town || place.county)) {
                cityInput.value = place.city || place.town || place.county;
              }
              if (stateInput && place.state) {
                stateInput.value = place.state;
              }
              if (latInput && typeof place.lat === "number") {
                latInput.value = place.lat.toFixed(6);
              }
              if (lngInput && typeof place.lon === "number") {
                lngInput.value = place.lon.toFixed(6);
              }
              input.dispatchEvent(
                new CustomEvent("cho:place-selected", {
                  bubbles: true,
                  detail: {
                    lat: place.lat,
                    lon: place.lon,
                    formatted: place.formatted || "",
                    address_line1: place.address_line1 || "",
                    city: place.city || place.town || place.county || "",
                    state: place.state || "",
                  },
                })
              );
              hide();
            });
            list.appendChild(btn);
          });
          list.style.display = "block";
        } catch (_) {
          hide();
        }
      }, 260);
    });

    document.addEventListener("click", function (event) {
      if (!wrap.contains(event.target)) hide();
    });
  });
})();
