(function () {
    "use strict";

    function b64urlToBuffer(b64url) {
        var pad = "=".repeat((4 - (b64url.length % 4)) % 4);
        var b64 = (b64url + pad).replace(/-/g, "+").replace(/_/g, "/");
        var raw = window.atob(b64);
        var arr = new Uint8Array(raw.length);
        for (var i = 0; i < raw.length; i++) {
            arr[i] = raw.charCodeAt(i);
        }
        return arr.buffer;
    }

    function bufferToB64url(buffer) {
        var bytes = new Uint8Array(buffer);
        var bin = "";
        for (var i = 0; i < bytes.byteLength; i++) {
            bin += String.fromCharCode(bytes[i]);
        }
        return window.btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
    }

    function getCookie(name) {
        var match = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
        return match ? decodeURIComponent(match[1]) : "";
    }

    function detectDeviceLabel() {
        var ua = navigator.userAgent || "";
        if (/iPhone/i.test(ua)) return "iPhone (Face ID / Touch ID)";
        if (/iPad/i.test(ua)) return "iPad (Face ID / Touch ID)";
        if (/Macintosh/i.test(ua)) return "Mac (Touch ID)";
        if (/Android/i.test(ua)) return "Android (Fingerprint / Face)";
        if (/Windows/i.test(ua)) return "Windows Hello";
        return "My Device Passkey";
    }

    function setStatus(el, message, isError) {
        if (!el) return;
        el.hidden = false;
        el.textContent = message;
        el.className = "auth-alert " + (isError ? "auth-alert-error" : "auth-alert-info");
    }

    function ensureWebAuthnReady(statusEl) {
        if (!window.PublicKeyCredential || !navigator.credentials) {
            setStatus(
                statusEl,
                "Passkeys (Face ID / Fingerprint) are not supported in this browser.",
                true
            );
            return false;
        }
        if (window.location.hostname === "127.0.0.1") {
            var localhostUrl = window.location.href.replace("://127.0.0.1", "://localhost");
            setStatus(
                statusEl,
                "Browsers require localhost instead of 127.0.0.1 for Face ID / Passkeys. Open: " + localhostUrl,
                true
            );
            return false;
        }
        return true;
    }

    // 1. Passkey Login (Face ID / Touch ID / Fingerprint / Windows Hello)
    var loginBtn = document.querySelector("[data-passkey-login]");
    if (loginBtn) {
        var loginStatus = document.querySelector("[data-passkey-login-status]");
        loginBtn.addEventListener("click", async function () {
            if (!ensureWebAuthnReady(loginStatus)) return;
            loginBtn.disabled = true;
            setStatus(loginStatus, "Waiting for Face ID / Fingerprint confirmation...", false);
            try {
                var identifierInput = document.querySelector("input[name='identifier']");
                var nextInput = document.querySelector("input[name='next']");
                var csrf = getCookie("csrftoken");

                var optResp = await fetch(loginBtn.getAttribute("data-options-url"), {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrf
                    },
                    credentials: "same-origin",
                    body: JSON.stringify({
                        identifier: identifierInput ? identifierInput.value.trim() : ""
                    })
                });
                var options = await optResp.json();
                if (!optResp.ok) {
                    throw new Error(options.error || "Could not start passkey sign-in.");
                }

                options.challenge = b64urlToBuffer(options.challenge);
                if (Array.isArray(options.allowCredentials)) {
                    options.allowCredentials = options.allowCredentials.map(function (cred) {
                        return Object.assign({}, cred, { id: b64urlToBuffer(cred.id) });
                    });
                }

                var assertion = await navigator.credentials.get({ publicKey: options });
                if (!assertion) {
                    throw new Error("Passkey sign-in was cancelled.");
                }

                var verifyPayload = {
                    id: assertion.id,
                    rawId: bufferToB64url(assertion.rawId),
                    type: assertion.type,
                    next: nextInput ? nextInput.value : "",
                    response: {
                        clientDataJSON: bufferToB64url(assertion.response.clientDataJSON),
                        authenticatorData: bufferToB64url(assertion.response.authenticatorData),
                        signature: bufferToB64url(assertion.response.signature),
                        userHandle: assertion.response.userHandle
                            ? bufferToB64url(assertion.response.userHandle)
                            : null
                    }
                };

                var verifyResp = await fetch(loginBtn.getAttribute("data-verify-url"), {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrf
                    },
                    credentials: "same-origin",
                    body: JSON.stringify(verifyPayload)
                });
                var result = await verifyResp.json();
                if (!verifyResp.ok || !result.ok) {
                    throw new Error(result.error || "Passkey verification failed.");
                }

                setStatus(loginStatus, "Verified! Redirecting...", false);
                window.location.href = result.redirect_url || "/";
            } catch (err) {
                var msg = err && err.name === "NotAllowedError"
                    ? "Passkey prompt was cancelled or timed out. Make sure you registered a passkey in Profile first."
                    : (err && err.message ? err.message : "Passkey sign-in failed.");
                setStatus(loginStatus, msg, true);
                loginBtn.disabled = false;
            }
        });
    }

    // 2. Passkey Registration (Profile page for Customers & Riders)
    var regBtn = document.querySelector("[data-passkey-register]");
    if (regBtn) {
        var regStatus = document.querySelector("[data-passkey-register-status]");
        var nameInput = document.querySelector("[data-passkey-name]");
        if (nameInput && !nameInput.value) {
            nameInput.placeholder = detectDeviceLabel();
        }
        regBtn.addEventListener("click", async function () {
            if (!ensureWebAuthnReady(regStatus)) return;
            regBtn.disabled = true;
            setStatus(regStatus, "Confirm with Face ID, Touch ID, Fingerprint, or Windows Hello...", false);
            try {
                var csrf = getCookie("csrftoken");
                var optResp = await fetch(regBtn.getAttribute("data-options-url"), {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrf
                    },
                    credentials: "same-origin",
                    body: "{}"
                });
                var options = await optResp.json();
                if (!optResp.ok) {
                    throw new Error(options.error || "Could not start passkey setup.");
                }

                options.challenge = b64urlToBuffer(options.challenge);
                options.user.id = b64urlToBuffer(options.user.id);
                if (Array.isArray(options.excludeCredentials)) {
                    options.excludeCredentials = options.excludeCredentials.map(function (cred) {
                        return Object.assign({}, cred, { id: b64urlToBuffer(cred.id) });
                    });
                }

                var credential = await navigator.credentials.create({ publicKey: options });
                if (!credential) {
                    throw new Error("Passkey setup was cancelled.");
                }

                var transports = typeof credential.response.getTransports === "function"
                    ? credential.response.getTransports()
                    : [];
                var label = (nameInput && nameInput.value.trim()) || detectDeviceLabel();

                var verifyPayload = {
                    id: credential.id,
                    rawId: bufferToB64url(credential.rawId),
                    type: credential.type,
                    name: label,
                    response: {
                        clientDataJSON: bufferToB64url(credential.response.clientDataJSON),
                        attestationObject: bufferToB64url(credential.response.attestationObject),
                        transports: transports
                    }
                };

                var verifyResp = await fetch(regBtn.getAttribute("data-verify-url"), {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrf
                    },
                    credentials: "same-origin",
                    body: JSON.stringify(verifyPayload)
                });
                var result = await verifyResp.json();
                if (!verifyResp.ok || !result.ok) {
                    throw new Error(result.error || "Could not save passkey.");
                }

                setStatus(regStatus, "Passkey added! You can now sign in with Face ID or Fingerprint.", false);
                window.setTimeout(function () {
                    window.location.reload();
                }, 700);
            } catch (err) {
                var msg = err && err.name === "NotAllowedError"
                    ? "Passkey creation was cancelled or this device already has a passkey for your account."
                    : (err && err.message ? err.message : "Could not add passkey.");
                setStatus(regStatus, msg, true);
                regBtn.disabled = false;
            }
        });
    }
})();
