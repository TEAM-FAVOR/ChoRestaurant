import hashlib
import json
import struct
from unittest.mock import MagicMock, patch

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import GoogleAccount, RiderProfile, UserPasskey, UserRole
from apps.accounts.passkeys import b64url_encode

User = get_user_model()


def _build_es256_attestation(rp_id: str, credential_id: bytes):
    """Generate a real ECDSA P-256 keypair and valid WebAuthn CBOR attestationObject."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    pub_numbers = private_key.public_key().public_numbers()
    cose_key = {
        1: 2,  # kty: EC2
        3: -7,  # alg: ES256
        -1: 1,  # crv: P-256
        -2: pub_numbers.x.to_bytes(32, "big"),
        -3: pub_numbers.y.to_bytes(32, "big"),
    }
    rp_hash = hashlib.sha256(rp_id.encode("utf-8")).digest()
    flags = bytes([0x41])  # UP (0x01) + AT (0x40)
    sign_count = struct.pack(">I", 1)
    aaguid = b"\x00" * 16
    cred_len = struct.pack(">H", len(credential_id))
    auth_data = rp_hash + flags + sign_count + aaguid + cred_len + credential_id + cbor2.dumps(cose_key)
    attestation_obj = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
    return private_key, attestation_obj


def _build_es256_assertion(private_key, rp_id: str, challenge: str, origin: str, sign_count: int = 2):
    client_data_bytes = json.dumps(
        {"type": "webauthn.get", "challenge": challenge, "origin": origin}
    ).encode("utf-8")
    rp_hash = hashlib.sha256(rp_id.encode("utf-8")).digest()
    auth_data_bytes = rp_hash + bytes([0x01]) + struct.pack(">I", sign_count)
    signed_payload = auth_data_bytes + hashlib.sha256(client_data_bytes).digest()
    signature = private_key.sign(signed_payload, ec.ECDSA(hashes.SHA256()))
    return client_data_bytes, auth_data_bytes, signature


@override_settings(
    GOOGLE_OAUTH_CLIENT_ID="google-client-123.apps.googleusercontent.com",
    GOOGLE_OAUTH_CLIENT_SECRET="google-secret-xyz",
    CELERY_TASK_ALWAYS_EAGER=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SMS_PROVIDER="console",
)
class GoogleOAuthFlowTests(TestCase):
    def _mock_google_exchange(self, mock_post, mock_get, *, sub, email, given="Ama", family="Koomson"):
        token_resp = MagicMock()
        token_resp.json.return_value = {"access_token": "ya29.test-token"}
        mock_post.return_value = token_resp

        userinfo_resp = MagicMock()
        userinfo_resp.json.return_value = {
            "sub": sub,
            "email": email,
            "email_verified": True,
            "given_name": given,
            "family_name": family,
            "picture": "https://lh3.googleusercontent.com/avatar.png",
        }
        mock_get.return_value = userinfo_resp

    @patch("apps.accounts.google_auth.requests.get")
    @patch("apps.accounts.google_auth.requests.post")
    def test_customer_signup_and_login_with_google(self, mock_post, mock_get):
        start = self.client.get(reverse("accounts:google-login") + "?role=CUSTOMER")
        self.assertEqual(start.status_code, 302)
        self.assertIn("accounts.google.com/o/oauth2/v2/auth", start["Location"])
        state = self.client.session["google_oauth_state"]

        self._mock_google_exchange(mock_post, mock_get, sub="sub-cust-1", email="ama.gmail@gmail.com")
        cb = self.client.get(reverse("accounts:google-callback"), {"code": "auth-code-1", "state": state})
        self.assertEqual(cb.status_code, 302)
        self.assertEqual(cb["Location"], reverse("home"))

        user = User.objects.get(email="ama.gmail@gmail.com")
        self.assertEqual(user.role, UserRole.CUSTOMER)
        self.assertTrue(user.is_email_verified)
        self.assertTrue(GoogleAccount.objects.filter(user=user, google_sub="sub-cust-1").exists())

    @patch("apps.accounts.google_auth.requests.get")
    @patch("apps.accounts.google_auth.requests.post")
    def test_rider_signup_with_google_creates_unverified_rider(self, mock_post, mock_get):
        start = self.client.get(reverse("accounts:google-login") + "?role=RIDER")
        self.assertEqual(start.status_code, 302)
        state = self.client.session["google_oauth_state"]

        self._mock_google_exchange(mock_post, mock_get, sub="sub-rider-1", email="kofi.rider@gmail.com", given="Kofi")
        cb = self.client.get(reverse("accounts:google-callback"), {"code": "auth-code-2", "state": state})
        self.assertEqual(cb.status_code, 302)
        self.assertEqual(cb["Location"], reverse("delivery:rider-dashboard"))

        user = User.objects.get(email="kofi.rider@gmail.com")
        self.assertEqual(user.role, UserRole.RIDER)
        profile = RiderProfile.objects.get(user=user)
        self.assertFalse(profile.is_verified)

    @patch("apps.accounts.google_auth.requests.get")
    @patch("apps.accounts.google_auth.requests.post")
    def test_staff_and_admin_cannot_use_google_login(self, mock_post, mock_get):
        User.objects.create_user(
            username="staff_google_block",
            email="staff.block@gmail.com",
            password="Password123!",
            role=UserRole.STAFF,
        )
        self.client.get(reverse("accounts:google-login") + "?role=CUSTOMER")
        state = self.client.session["google_oauth_state"]

        self._mock_google_exchange(mock_post, mock_get, sub="sub-staff-1", email="staff.block@gmail.com")
        cb = self.client.get(reverse("accounts:google-callback"), {"code": "auth-code-3", "state": state})
        self.assertEqual(cb.status_code, 302)
        self.assertEqual(cb["Location"], reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_google_callback_rejects_invalid_state(self):
        self.client.get(reverse("accounts:google-login"))
        cb = self.client.get(reverse("accounts:google-callback"), {"code": "bad", "state": "wrong-state"})
        self.assertEqual(cb.status_code, 302)
        self.assertEqual(cb["Location"], reverse("accounts:login"))

    @patch("apps.accounts.google_auth.requests.get")
    @patch("apps.accounts.google_auth.requests.post")
    def test_customer_google_login_ignores_staff_dashboard_next_url(self, mock_post, mock_get):
        start = self.client.get(reverse("accounts:google-login") + "?role=CUSTOMER&next=/dashboard/")
        self.assertEqual(start.status_code, 302)
        state = self.client.session["google_oauth_state"]

        self._mock_google_exchange(mock_post, mock_get, sub="sub-cust-dash", email="cust.dash@gmail.com")
        cb = self.client.get(reverse("accounts:google-callback"), {"code": "auth-code-4", "state": state})
        self.assertEqual(cb.status_code, 302)
        self.assertEqual(cb["Location"], reverse("home"))


class WebAuthnPasskeyTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="passkey_customer",
            email="passkey-customer@gmail.com",
            password="Password123!",
            role=UserRole.CUSTOMER,
        )
        self.rider = User.objects.create_user(
            username="passkey_rider",
            email="passkey-rider@gmail.com",
            password="Password123!",
            role=UserRole.RIDER,
        )
        RiderProfile.objects.get_or_create(user=self.rider)
        self.staff = User.objects.create_user(
            username="passkey_staff",
            email="passkey-staff@example.com",
            password="Password123!",
            role=UserRole.STAFF,
        )

    def test_customer_and_rider_full_passkey_register_and_login_cycle(self):
        for user, expected_redirect in (
            (self.customer, reverse("home")),
            (self.rider, reverse("delivery:rider-dashboard")),
        ):
            self.client.force_login(user)

            # 1. Request registration options on localhost
            opt_resp = self.client.post(
                reverse("accounts:passkey-register-options"),
                data="{}",
                content_type="application/json",
                HTTP_HOST="localhost:8000",
            )
            self.assertEqual(opt_resp.status_code, 200)
            options = opt_resp.json()
            self.assertEqual(options["rp"]["id"], "localhost")
            challenge = options["challenge"]

            # 2. Simulate Face ID / Touch ID attestation with real ECDSA P-256 keypair
            cred_id = f"cred-{user.username}".encode("utf-8")
            private_key, attestation_obj = _build_es256_attestation("localhost", cred_id)
            client_data = json.dumps(
                {"type": "webauthn.create", "challenge": challenge, "origin": "http://localhost:8000"}
            ).encode("utf-8")

            verify_resp = self.client.post(
                reverse("accounts:passkey-register-verify"),
                data=json.dumps(
                    {
                        "id": b64url_encode(cred_id),
                        "rawId": b64url_encode(cred_id),
                        "name": "iPhone Face ID",
                        "response": {
                            "clientDataJSON": b64url_encode(client_data),
                            "attestationObject": b64url_encode(attestation_obj),
                            "transports": ["internal"],
                        },
                    }
                ),
                content_type="application/json",
                HTTP_HOST="localhost:8000",
            )
            self.assertEqual(verify_resp.status_code, 201)
            self.assertTrue(UserPasskey.objects.filter(user=user, name="iPhone Face ID").exists())

            # 3. Log out and sign back in using the Passkey
            self.client.logout()
            login_opt = self.client.post(
                reverse("accounts:passkey-login-options"),
                data=json.dumps({"identifier": user.email}),
                content_type="application/json",
                HTTP_HOST="localhost:8000",
            )
            self.assertEqual(login_opt.status_code, 200)
            login_options = login_opt.json()
            self.assertEqual(len(login_options["allowCredentials"]), 1)

            c_data, a_data, sig = _build_es256_assertion(
                private_key, "localhost", login_options["challenge"], "http://localhost:8000", sign_count=2
            )
            login_verify = self.client.post(
                reverse("accounts:passkey-login-verify"),
                data=json.dumps(
                    {
                        "id": b64url_encode(cred_id),
                        "rawId": b64url_encode(cred_id),
                        "response": {
                            "clientDataJSON": b64url_encode(c_data),
                            "authenticatorData": b64url_encode(a_data),
                            "signature": b64url_encode(sig),
                        },
                    }
                ),
                content_type="application/json",
                HTTP_HOST="localhost:8000",
            )
            self.assertEqual(login_verify.status_code, 200)
            payload = login_verify.json()
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["redirect_url"], expected_redirect)
            self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_passkey_rejects_forged_signature(self):
        self.client.force_login(self.customer)
        opt = self.client.post(
            reverse("accounts:passkey-register-options"),
            data="{}",
            content_type="application/json",
            HTTP_HOST="localhost:8000",
        ).json()
        cred_id = b"cred-forged-test"
        _, attestation_obj = _build_es256_attestation("localhost", cred_id)
        client_data = json.dumps(
            {"type": "webauthn.create", "challenge": opt["challenge"], "origin": "http://localhost:8000"}
        ).encode("utf-8")
        self.client.post(
            reverse("accounts:passkey-register-verify"),
            data=json.dumps(
                {
                    "id": b64url_encode(cred_id),
                    "rawId": b64url_encode(cred_id),
                    "response": {
                        "clientDataJSON": b64url_encode(client_data),
                        "attestationObject": b64url_encode(attestation_obj),
                    },
                }
            ),
            content_type="application/json",
            HTTP_HOST="localhost:8000",
        )
        self.client.logout()

        login_opt = self.client.post(
            reverse("accounts:passkey-login-options"),
            data="{}",
            content_type="application/json",
            HTTP_HOST="localhost:8000",
        ).json()
        wrong_key = ec.generate_private_key(ec.SECP256R1())
        c_data, a_data, bad_sig = _build_es256_assertion(
            wrong_key, "localhost", login_opt["challenge"], "http://localhost:8000", sign_count=2
        )
        resp = self.client.post(
            reverse("accounts:passkey-login-verify"),
            data=json.dumps(
                {
                    "id": b64url_encode(cred_id),
                    "rawId": b64url_encode(cred_id),
                    "response": {
                        "clientDataJSON": b64url_encode(c_data),
                        "authenticatorData": b64url_encode(a_data),
                        "signature": b64url_encode(bad_sig),
                    },
                }
            ),
            content_type="application/json",
            HTTP_HOST="localhost:8000",
        )
        self.assertEqual(resp.status_code, 401)

    def test_staff_cannot_register_passkey(self):
        self.client.force_login(self.staff)
        resp = self.client.post(
            reverse("accounts:passkey-register-options"),
            data="{}",
            content_type="application/json",
            HTTP_HOST="localhost:8000",
        )
        self.assertEqual(resp.status_code, 403)

    def test_login_register_and_profile_render_google_and_passkey_controls(self):
        login_page = self.client.get(reverse("accounts:login"))
        self.assertContains(login_page, "Continue with Google")
        self.assertContains(login_page, "Sign in with Passkey")

        reg_page = self.client.get(reverse("accounts:register"))
        self.assertContains(reg_page, "Continue with Google")

        rider_reg = self.client.get(reverse("accounts:register-rider"))
        self.assertContains(rider_reg, "Continue with Google as a Rider")

        self.client.force_login(self.rider)
        profile_page = self.client.get(reverse("accounts:profile"))
        self.assertEqual(profile_page.status_code, 200)
        self.assertContains(profile_page, "Passkeys &amp; Google Sign-In")
        self.assertContains(profile_page, "Add Passkey")
