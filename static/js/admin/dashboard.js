(function () {
    "use strict";

    var root = document.documentElement;
    var button = document.getElementById("theme");
    var storageKey = "dash-theme";

    function applyTheme(theme) {
        if (theme === "dark") {
            root.dataset.theme = "dark";
        } else {
            root.dataset.theme = "light";
        }

        if (button) {
            button.setAttribute(
                "aria-label",
                theme === "dark" ? "Switch to light appearance" : "Switch to dark appearance"
            );
        }
    }

    var savedTheme = null;

    try {
        savedTheme = localStorage.getItem(storageKey);
    } catch (error) {
        savedTheme = null;
    }

    if (savedTheme === "dark" || savedTheme === "light") {
        applyTheme(savedTheme);
    } else {
        applyTheme(
            window.matchMedia &&
            window.matchMedia("(prefers-color-scheme: dark)").matches
                ? "dark"
                : "light"
        );
    }

    if (button) {
        button.addEventListener("click", function () {
            var nextTheme = root.dataset.theme === "dark" ? "light" : "dark";
            applyTheme(nextTheme);

            try {
                localStorage.setItem(storageKey, nextTheme);
            } catch (error) {
                // Theme still works for the current page if storage is unavailable.
            }
        });
    }

    // Animate report bars using their existing server-rendered dimensions.
    document.querySelectorAll(".bars i").forEach(function (bar, index) {
        var height = bar.style.height;
        bar.style.setProperty("--bar-height", height || "0%");
        bar.style.animationDelay = Math.min(index * 18, 400) + "ms";
    });

    document.querySelectorAll(".track i").forEach(function (track) {
        var width = track.style.width;
        track.style.setProperty("--track-width", width || "0%");
    });

    // Avoid accidental repeated submission while a form is processing.
    document.querySelectorAll("form").forEach(function (form) {
        form.addEventListener("submit", function () {
            var submit = form.querySelector('button[type="submit"], input[type="submit"]');
            if (submit) {
                submit.setAttribute("aria-busy", "true");
            }
        });
    });

    // Responsive mobile navigation drawer toggle for storefront, accounts, and rider pages.
    document.querySelectorAll("[data-mobile-nav]").forEach(function (nav) {
        var toggle = nav.querySelector("[data-nav-toggle]");
        if (!toggle) return;

        function setOpen(open) {
            nav.classList.toggle("is-open", open);
            toggle.setAttribute("aria-expanded", open ? "true" : "false");
        }

        toggle.addEventListener("click", function () {
            setOpen(!nav.classList.contains("is-open"));
        });

        document.addEventListener("click", function (event) {
            if (!nav.contains(event.target)) {
                setOpen(false);
            }
        });

        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape") {
                setOpen(false);
            }
        });
    });
})();
