"""
SMS & Instant Phone Alert providers for ChoRestaurant notifications.
Supports:
  - console   : Logs formatted message locally for development (default)
  - telegram  : Free unlimited Telegram Bot API push alerts to your phone
  - callmebot : Free WhatsApp alerts via CallMeBot API (alias: whatsapp)
  - arkesel   : Arkesel SMS API v2 (popular in Ghana)
  - hubtel    : Hubtel SMS API (popular in Ghana)
  - twilio    : Twilio Programmable Messaging API
  - webhook   : Generic JSON POST to NOTIFICATION_SMS_GATEWAY_URL
"""
import logging
import re

import requests
from django.conf import settings

logger = logging.getLogger(__name__)
SMS_TIMEOUT_SECONDS = 8


def normalize_phone_number(phone: str, default_country_code: str = "233") -> str:
    """
    Normalize a phone number to international E.164 digits without leading '+'.
    Examples (Ghana default 233):
      '0549920363'     -> '233549920363'
      '+233 24 000 01' -> '2332400001'
    """
    cleaned = re.sub(r"[^\d+]", "", (phone or "").strip())
    if not cleaned:
        raise RuntimeError("Recipient has no phone number for SMS delivery.")
    if cleaned.startswith("+"):
        digits = cleaned[1:]
    elif cleaned.startswith("00"):
        digits = cleaned[2:]
    elif cleaned.startswith("0") and len(cleaned) == 10:
        digits = default_country_code + cleaned[1:]
    else:
        digits = cleaned
    if len(digits) < 9:
        raise RuntimeError(f"Invalid phone number for SMS delivery: {phone}")
    return digits


def send_sms(*, phone_number: str, message: str, title: str = "") -> dict:
    """Dispatch an SMS or instant phone alert using the configured SMS_PROVIDER."""
    provider = (getattr(settings, "SMS_PROVIDER", "console") or "console").strip().lower()
    sender_id = (getattr(settings, "SMS_SENDER_ID", "ChoKitchen") or "ChoKitchen")[:11]
    body = f"{title}: {message}" if title and not message.lower().startswith(title.lower()) else message
    body = body[:450]

    if provider == "telegram":
        bot_token = getattr(settings, "TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = getattr(settings, "TELEGRAM_CHAT_ID", "").strip()
        if not bot_token or not chat_id:
            raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required for Telegram alerts.")
        restaurant = getattr(settings, "RESTAURANT_NAME", "Cho Restaurant")
        text = f"🍽️ {restaurant}\n{body}"
        resp = requests.post(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=SMS_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data.get('description', data)}")
        return {
            "provider": "telegram",
            "to": f"telegram:{chat_id}",
            "message_id": data.get("result", {}).get("message_id"),
        }

    digits = normalize_phone_number(phone_number)
    e164 = f"+{digits}"

    if provider in ("callmebot", "whatsapp"):
        api_key = getattr(settings, "CALLMEBOT_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("CALLMEBOT_API_KEY is required for CallMeBot WhatsApp alerts.")
        override_phone = getattr(settings, "CALLMEBOT_PHONE", "").strip()
        target_phone = f"+{normalize_phone_number(override_phone)}" if override_phone else e164
        restaurant = getattr(settings, "RESTAURANT_NAME", "Cho Restaurant")
        resp = requests.get(
            "https://api.callmebot.com/whatsapp.php",
            params={
                "phone": target_phone,
                "text": f"*{restaurant}* — {body}",
                "apikey": api_key,
            },
            timeout=SMS_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        if "error" in resp.text.lower() and "queued" not in resp.text.lower():
            raise RuntimeError(f"CallMeBot WhatsApp error: {resp.text.strip()[:200]}")
        return {
            "provider": "callmebot",
            "to": target_phone,
            "status_code": resp.status_code,
        }

    if provider == "console":
        logger.info("[SMS:console] To=%s From=%s Body=%s", e164, sender_id, body)
        print(f"\n--- SMS [console] ---\nTo: {e164}\nFrom: {sender_id}\n{body}\n---------------------\n")
        return {"provider": "console", "to": e164, "status": "sent"}

    if provider == "arkesel":
        api_key = getattr(settings, "ARKESEL_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("ARKESEL_API_KEY is not configured.")
        resp = requests.post(
            "https://sms.arkesel.com/api/v2/sms/send",
            headers={"api-key": api_key, "Content-Type": "application/json"},
            json={"sender": sender_id, "message": body, "recipients": [digits]},
            timeout=SMS_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        return {"provider": "arkesel", "to": e164, "response": resp.json()}

    if provider == "hubtel":
        client_id = getattr(settings, "HUBTEL_CLIENT_ID", "").strip()
        client_secret = getattr(settings, "HUBTEL_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            raise RuntimeError("HUBTEL_CLIENT_ID and HUBTEL_CLIENT_SECRET are required for Hubtel SMS.")
        resp = requests.get(
            "https://smsc.hubtel.com/v1/messages/send",
            params={
                "clientid": client_id,
                "clientsecret": client_secret,
                "from": sender_id,
                "to": digits,
                "content": body,
            },
            timeout=SMS_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        return {"provider": "hubtel", "to": e164, "status_code": resp.status_code}

    if provider == "twilio":
        sid = getattr(settings, "TWILIO_ACCOUNT_SID", "").strip()
        token = getattr(settings, "TWILIO_AUTH_TOKEN", "").strip()
        from_num = getattr(settings, "TWILIO_FROM_NUMBER", "").strip()
        if not sid or not token or not from_num:
            raise RuntimeError("TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and TWILIO_FROM_NUMBER are required.")
        resp = requests.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            auth=(sid, token),
            data={"To": e164, "From": from_num, "Body": body},
            timeout=SMS_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        return {"provider": "twilio", "to": e164, "sid": resp.json().get("sid")}

    if provider == "webhook":
        gateway_url = getattr(settings, "NOTIFICATION_SMS_GATEWAY_URL", "").strip()
        if not gateway_url:
            raise RuntimeError("NOTIFICATION_SMS_GATEWAY_URL is not configured.")
        headers = {"Content-Type": "application/json"}
        api_key = getattr(settings, "SMS_GATEWAY_API_KEY", "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        resp = requests.post(
            gateway_url,
            headers=headers,
            json={"to": e164, "from": sender_id, "message": body},
            timeout=SMS_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        return {"provider": "webhook", "to": e164, "status_code": resp.status_code}

    raise RuntimeError(f"Unsupported SMS_PROVIDER: {provider}")
