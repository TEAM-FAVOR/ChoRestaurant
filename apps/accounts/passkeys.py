"""
WebAuthn / FIDO2 Passkey authentication (Face ID, Touch ID, Fingerprint, Windows Hello)
for ChoRestaurant Customers and Delivery Riders.
Implements real W3C WebAuthn challenge, origin, rpIdHash, COSE public-key parsing (ES256 & RS256),
and cryptographic assertion verification using cbor2 + cryptography.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import secrets
import struct

import cbor2
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .models import User, UserPasskey, UserRole

ALLOWED_PASSKEY_ROLES = (UserRole.CUSTOMER, UserRole.RIDER)
COSE_ALG_ES256 = -7
COSE_ALG_RS256 = -257


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(value: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise ValueError("Empty base64url payload.")
    pad = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + pad)


def _request_hostname(request: HttpRequest) -> str:
    host = request.get_host().strip().lower()
    if host.startswith("["):
        return host.split("]")[0].lstrip("[")
    return host.split(":")[0]


def get_rp_id(request: HttpRequest) -> str:
    configured = getattr(settings, "PASSKEY_RP_ID", "").strip().lower()
    if configured:
        return configured
    hostname = _request_hostname(request)
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        return hostname
    # Browsers disallow IP literals (like 127.0.0.1) as WebAuthn RP IDs.
    raise ValueError(
        "Passkeys (Face ID / Fingerprint / Windows Hello) require a domain name such as "
        "http://localhost:8000 instead of an IP address like 127.0.0.1."
    )


def get_expected_origin(request: HttpRequest) -> str:
    scheme = "https" if request.is_secure() else "http"
    return f"{scheme}://{request.get_host()}"


def _is_passkey_eligible(user: User) -> bool:
    return (
        user is not None
        and user.is_active
        and user.role in ALLOWED_PASSKEY_ROLES
        and not user.is_superuser
        and not user.is_staff
    )


def _cose_key_to_pem(cose_key: dict) -> tuple[str, int]:
    kty = cose_key.get(1)
    alg = cose_key.get(3)

    if kty == 2 and alg == COSE_ALG_ES256:
        crv = cose_key.get(-1)
        x_bytes = cose_key.get(-2)
        y_bytes = cose_key.get(-3)
        if crv != 1 or not isinstance(x_bytes, bytes) or not isinstance(y_bytes, bytes):
            raise ValueError("Invalid ES256 COSE public key parameters.")
        x = int.from_bytes(x_bytes, "big")
        y = int.from_bytes(y_bytes, "big")
        pub_key = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
        pem = pub_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")
        return pem, COSE_ALG_ES256

    if kty == 3 and alg == COSE_ALG_RS256:
        n_bytes = cose_key.get(-1)
        e_bytes = cose_key.get(-2)
        if not isinstance(n_bytes, bytes) or not isinstance(e_bytes, bytes):
            raise ValueError("Invalid RS256 COSE public key parameters.")
        n = int.from_bytes(n_bytes, "big")
        e = int.from_bytes(e_bytes, "big")
        pub_key = rsa.RSAPublicNumbers(e, n).public_key()
        pem = pub_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")
        return pem, COSE_ALG_RS256

    raise ValueError(f"Unsupported passkey algorithm (kty={kty}, alg={alg}). Expected ES256 or RS256.")


def parse_registration_response(
    *,
    client_data_bytes: bytes,
    attestation_bytes: bytes,
    expected_challenge: str,
    expected_origin: str,
    expected_rp_id: str,
) -> dict:
    client_data = json.loads(client_data_bytes.decode("utf-8"))
    if client_data.get("type") != "webauthn.create":
        raise ValueError("Invalid WebAuthn clientData type for registration.")
    if not hmac.compare_digest(str(client_data.get("challenge", "")), expected_challenge):
        raise ValueError("Passkey registration challenge mismatch.")
    if client_data.get("origin") != expected_origin:
        raise ValueError(f"Origin mismatch: expected {expected_origin}.")

    attestation = cbor2.loads(attestation_bytes)
    auth_data = attestation.get("authData")
    if not isinstance(auth_data, bytes) or len(auth_data) < 55:
        raise ValueError("Malformed WebAuthn authenticator data.")

    rp_id_hash = auth_data[:32]
    expected_rp_hash = hashlib.sha256(expected_rp_id.encode("utf-8")).digest()
    if not hmac.compare_digest(rp_id_hash, expected_rp_hash):
        raise ValueError("Relying Party ID hash mismatch.")

    flags = auth_data[32]
    user_present = bool(flags & 0x01)
    attested_cred_data = bool(flags & 0x40)
    if not user_present or not attested_cred_data:
        raise ValueError("Authenticator did not confirm user presence or attested credential data.")

    sign_count = struct.unpack(">I", auth_data[33:37])[0]
    cred_id_len = struct.unpack(">H", auth_data[53:55])[0]
    cred_id_end = 55 + cred_id_len
    if len(auth_data) <= cred_id_end:
        raise ValueError("Truncated credential ID or public key in attestation.")

    credential_id_bytes = auth_data[55:cred_id_end]
    cose_key = cbor2.loads(auth_data[cred_id_end:])
    if not isinstance(cose_key, dict):
        raise ValueError("Invalid COSE key structure.")

    public_key_pem, alg = _cose_key_to_pem(cose_key)
    return {
        "credential_id": b64url_encode(credential_id_bytes),
        "public_key_pem": public_key_pem,
        "algorithm": alg,
        "sign_count": sign_count,
    }


def verify_authentication_response(
    *,
    passkey: UserPasskey,
    client_data_bytes: bytes,
    auth_data_bytes: bytes,
    signature_bytes: bytes,
    expected_challenge: str,
    expected_origin: str,
    expected_rp_id: str,
) -> int:
    client_data = json.loads(client_data_bytes.decode("utf-8"))
    if client_data.get("type") != "webauthn.get":
        raise ValueError("Invalid WebAuthn clientData type for authentication.")
    if not hmac.compare_digest(str(client_data.get("challenge", "")), expected_challenge):
        raise ValueError("Passkey login challenge mismatch.")
    if client_data.get("origin") != expected_origin:
        raise ValueError(f"Origin mismatch: expected {expected_origin}.")

    if len(auth_data_bytes) < 37:
        raise ValueError("Malformed authenticatorData.")

    rp_id_hash = auth_data_bytes[:32]
    expected_rp_hash = hashlib.sha256(expected_rp_id.encode("utf-8")).digest()
    if not hmac.compare_digest(rp_id_hash, expected_rp_hash):
        raise ValueError("Relying Party ID hash mismatch.")

    flags = auth_data_bytes[32]
    if not (flags & 0x01):
        raise ValueError("User presence check failed.")

    new_sign_count = struct.unpack(">I", auth_data_bytes[33:37])[0]
    if passkey.sign_count > 0 and new_sign_count > 0 and new_sign_count <= passkey.sign_count:
        raise ValueError("Passkey sign count did not advance (possible cloned authenticator).")

    signed_payload = auth_data_bytes + hashlib.sha256(client_data_bytes).digest()
    public_key = serialization.load_pem_public_key(passkey.public_key_pem.encode("ascii"))

    try:
        if passkey.algorithm == COSE_ALG_ES256:
            public_key.verify(signature_bytes, signed_payload, ec.ECDSA(hashes.SHA256()))
        elif passkey.algorithm == COSE_ALG_RS256:
            public_key.verify(signature_bytes, signed_payload, padding.PKCS1v15(), hashes.SHA256())
        else:
            raise ValueError(f"Unsupported stored passkey algorithm: {passkey.algorithm}")
    except InvalidSignature as exc:
        raise ValueError("Cryptographic passkey signature verification failed.") from exc

    return new_sign_count


@login_required
@require_POST
def passkey_register_options(request: HttpRequest) -> JsonResponse:
    user = request.user
    if not _is_passkey_eligible(user):
        return JsonResponse(
            {"error": "Passkey sign-in is enabled for Customer and Rider accounts only."},
            status=403,
        )

    try:
        rp_id = get_rp_id(request)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    challenge = b64url_encode(secrets.token_bytes(32))
    request.session["passkey_reg_challenge"] = challenge

    exclude_credentials = [
        {"type": "public-key", "id": cred_id}
        for cred_id in user.passkeys.values_list("credential_id", flat=True)
    ]

    options = {
        "challenge": challenge,
        "rp": {
            "name": getattr(settings, "PASSKEY_RP_NAME", settings.RESTAURANT_NAME),
            "id": rp_id,
        },
        "user": {
            "id": b64url_encode(str(user.pk).encode("utf-8")),
            "name": user.email or user.username,
            "displayName": user.get_full_name() or user.username,
        },
        "pubKeyCredParams": [
            {"type": "public-key", "alg": COSE_ALG_ES256},
            {"type": "public-key", "alg": COSE_ALG_RS256},
        ],
        "timeout": 60000,
        "attestation": "none",
        "excludeCredentials": exclude_credentials,
        "authenticatorSelection": {
            "residentKey": "preferred",
            "requireResidentKey": False,
            "userVerification": "preferred",
        },
    }
    return JsonResponse(options)


@login_required
@require_POST
def passkey_register_verify(request: HttpRequest) -> JsonResponse:
    user = request.user
    if not _is_passkey_eligible(user):
        return JsonResponse(
            {"error": "Passkey sign-in is enabled for Customer and Rider accounts only."},
            status=403,
        )

    expected_challenge = request.session.pop("passkey_reg_challenge", "")
    if not expected_challenge:
        return JsonResponse({"error": "Passkey registration session expired. Please try again."}, status=400)

    try:
        body = json.loads(request.body.decode("utf-8"))
        response_data = body.get("response") or {}
        client_data_bytes = b64url_decode(response_data.get("clientDataJSON", ""))
        attestation_bytes = b64url_decode(response_data.get("attestationObject", ""))
        rp_id = get_rp_id(request)
        origin = get_expected_origin(request)

        parsed = parse_registration_response(
            client_data_bytes=client_data_bytes,
            attestation_bytes=attestation_bytes,
            expected_challenge=expected_challenge,
            expected_origin=origin,
            expected_rp_id=rp_id,
        )
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    if UserPasskey.objects.filter(credential_id=parsed["credential_id"]).exists():
        return JsonResponse({"error": "This passkey is already registered."}, status=400)

    name = str(body.get("name") or "").strip()[:100] or "Face ID / Fingerprint Passkey"
    transports = response_data.get("transports") if isinstance(response_data.get("transports"), list) else []

    passkey = UserPasskey.objects.create(
        user=user,
        name=name,
        credential_id=parsed["credential_id"],
        public_key_pem=parsed["public_key_pem"],
        algorithm=parsed["algorithm"],
        sign_count=parsed["sign_count"],
        transports=transports,
    )
    return JsonResponse(
        {
            "ok": True,
            "passkey": {
                "id": passkey.pk,
                "name": passkey.name,
                "created_at": passkey.created_at.isoformat(),
            },
        },
        status=201,
    )


@login_required
@require_POST
def passkey_delete(request: HttpRequest, pk: int) -> HttpResponse:
    passkey = get_object_or_404(UserPasskey, pk=pk, user=request.user)
    passkey.delete()
    if "application/json" in request.headers.get("Accept", ""):
        return JsonResponse({"ok": True})
    from django.contrib import messages

    messages.info(request, f"Removed passkey '{passkey.name}'.")
    return redirect("accounts:profile")


@require_POST
def passkey_login_options(request: HttpRequest) -> JsonResponse:
    try:
        rp_id = get_rp_id(request)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    identifier = ""
    try:
        if request.body:
            data = json.loads(request.body.decode("utf-8"))
            identifier = str(data.get("identifier") or "").strip()
    except Exception:
        identifier = ""

    allow_credentials = []
    if identifier:
        user = (
            User.objects.filter(Q(username__iexact=identifier) | Q(email__iexact=identifier))
            .filter(role__in=ALLOWED_PASSKEY_ROLES, is_active=True, is_superuser=False, is_staff=False)
            .first()
        )
        if user is not None:
            for pk_obj in user.passkeys.all():
                cred = {"type": "public-key", "id": pk_obj.credential_id}
                if pk_obj.transports:
                    cred["transports"] = pk_obj.transports
                allow_credentials.append(cred)

    challenge = b64url_encode(secrets.token_bytes(32))
    request.session["passkey_auth_challenge"] = challenge

    options = {
        "challenge": challenge,
        "rpId": rp_id,
        "timeout": 60000,
        "userVerification": "preferred",
        "allowCredentials": allow_credentials,
    }
    return JsonResponse(options)


@require_POST
def passkey_login_verify(request: HttpRequest) -> JsonResponse:
    expected_challenge = request.session.pop("passkey_auth_challenge", "")
    if not expected_challenge:
        return JsonResponse({"error": "Passkey sign-in session expired. Please try again."}, status=400)

    try:
        body = json.loads(request.body.decode("utf-8"))
        credential_id = str(body.get("rawId") or body.get("id") or "").strip()
        response_data = body.get("response") or {}
        client_data_bytes = b64url_decode(response_data.get("clientDataJSON", ""))
        auth_data_bytes = b64url_decode(response_data.get("authenticatorData", ""))
        signature_bytes = b64url_decode(response_data.get("signature", ""))
        rp_id = get_rp_id(request)
        origin = get_expected_origin(request)
    except Exception as exc:
        return JsonResponse({"error": f"Invalid passkey payload: {exc}"}, status=400)

    passkey = UserPasskey.objects.select_related("user").filter(credential_id=credential_id).first()
    if passkey is None:
        return JsonResponse(
            {"error": "No ChoRestaurant account matches this passkey. Register your passkey in Profile first."},
            status=404,
        )

    user = passkey.user
    if not _is_passkey_eligible(user):
        return JsonResponse(
            {"error": "Passkey sign-in is only enabled for active Customer and Rider accounts."},
            status=403,
        )

    try:
        new_sign_count = verify_authentication_response(
            passkey=passkey,
            client_data_bytes=client_data_bytes,
            auth_data_bytes=auth_data_bytes,
            signature_bytes=signature_bytes,
            expected_challenge=expected_challenge,
            expected_origin=origin,
            expected_rp_id=rp_id,
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=401)

    passkey.sign_count = new_sign_count
    passkey.last_used_at = timezone.now()
    passkey.save(update_fields=["sign_count", "last_used_at", "updated_at"])

    guest_session_key = request.session.session_key
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    if user.role == UserRole.CUSTOMER:
        from apps.orders.views import merge_guest_cart_into_user_cart

        merge_guest_cart_into_user_cart(guest_session_key, user)

    next_candidate = str(body.get("next") or "").strip()
    next_allowed = (
        bool(next_candidate)
        and not next_candidate.startswith("/dashboard")
        and not next_candidate.startswith("/admin")
        and (not next_candidate.startswith("/delivery/rider") or user.role == UserRole.RIDER)
    )
    if next_allowed and url_has_allowed_host_and_scheme(
        next_candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        redirect_url = next_candidate
    elif user.role == UserRole.RIDER:
        redirect_url = reverse("delivery:rider-dashboard")
    else:
        redirect_url = reverse("home")

    return JsonResponse({"ok": True, "redirect_url": redirect_url})
