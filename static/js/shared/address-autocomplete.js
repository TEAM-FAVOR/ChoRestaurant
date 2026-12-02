(function () {
  "use strict";

  document.querySelectorAll("[data-geoapify-autocomplete]").forEach(function (input) {
    var apiKey = (input.dataset.geoapifyKey || "").trim();
    if (!apiKey) return;

    var cityInput = input.dataset.cityField ? document.getElementById(input.dataset.cityField) : null;
    var stateInput = input.dataset.stateField ? document.getElementById(input.dataset.stateField) : null;
    var latInput = input.dataset.latField ? document.getElementById(input.dataset.latField) : null;
    var lngInput = input.dataset.lngField ? document.getElementById(input.dataset.lngField) : null;

    var wrap = input.parentElement;
    wrap.style.position = "relative";

    var list = document.createElement("div");
    list.setAttribute("role", "listbox");
    list.style.cssText =
      "position:absolute;left:0;right:0;top:100%;z-index:35;margin-top:4px;border-radius:12px;" +
      "border:1px solid var(--glass-border);background:var(--surface);box-shadow:var(--glass-shadow);" +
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
          var url =
            "https://api.geoapify.com/v1/geocode/autocomplete?text=" +
            encodeURIComponent(q) +
            "&filter=countrycode:gh&limit=5&format=json&apiKey=" +
            encodeURIComponent(apiKey);
          var res = await fetch(url);
          if (!res.ok) return;
          var data = await res.json();
          var items = data.results || [];
          list.replaceChildren();
          if (!items.length) {
            hide();
            return;
          }
          items.forEach(function (place) {
            var btn = document.createElement("button");
            btn.type = "button";
            btn.textContent = place.formatted || place.address_line1 || "";
            btn.style.cssText =
              "display:block;width:100%;text-align:left;padding:10px 13px;border:0;border-bottom:1px solid var(--line);" +
              "background:transparent;color:var(--text);font:600 13px/1.35 inherit;cursor:pointer;";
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
              hide();
            });
            list.appendChild(btn);
          });
          list.style.display = "block";
        } catch (_) {
          hide();
        }
      }, 280);
    });

    document.addEventListener("click", function (event) {
      if (!wrap.contains(event.target)) hide();
    });
  });
})();
