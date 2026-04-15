import json
import os
from datetime import datetime, timezone

import requests
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.service_account import Credentials

GOOGLE_PLAY_SCOPE = "https://www.googleapis.com/auth/androidpublisher"
GOOGLE_PLAY_API_BASE = "https://androidpublisher.googleapis.com/androidpublisher/v3"
ACTIVE_GOOGLE_STATES = {"SUBSCRIPTION_STATE_ACTIVE", "SUBSCRIPTION_STATE_IN_GRACE_PERIOD"}
PAUSED_GOOGLE_STATES = {"SUBSCRIPTION_STATE_PAUSED", "SUBSCRIPTION_STATE_ON_HOLD"}


class GooglePlayBillingError(Exception):
    def __init__(self, message, status_code=500):
        super().__init__(message)
        self.status_code = status_code


def google_play_package_name(default="com.mototracker"):
    return (os.environ.get("GOOGLE_PLAY_PACKAGE_NAME") or default).strip()


def google_play_subscription_skus():
    raw = (os.environ.get("GOOGLE_PLAY_SUBSCRIPTION_SKUS") or "").strip()
    return [sku.strip() for sku in raw.split(",") if sku.strip()]


def billing_enabled():
    try:
        _load_service_account_info()
        return True
    except GooglePlayBillingError:
        return False


def _load_service_account_info():
    raw_json = (os.environ.get("GOOGLE_PLAY_SERVICE_ACCOUNT_JSON") or "").strip()
    if raw_json:
        try:
            return json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise GooglePlayBillingError(
                "GOOGLE_PLAY_SERVICE_ACCOUNT_JSON invalido.",
                status_code=500,
            ) from exc

    file_path = (os.environ.get("GOOGLE_PLAY_SERVICE_ACCOUNT_FILE") or "").strip()
    if file_path:
        try:
            with open(file_path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        except FileNotFoundError as exc:
            raise GooglePlayBillingError(
                "Arquivo GOOGLE_PLAY_SERVICE_ACCOUNT_FILE nao encontrado.",
                status_code=500,
            ) from exc
        except json.JSONDecodeError as exc:
            raise GooglePlayBillingError(
                "Arquivo GOOGLE_PLAY_SERVICE_ACCOUNT_FILE invalido.",
                status_code=500,
            ) from exc

    raise GooglePlayBillingError(
        "Google Play Billing ainda nao esta configurado no servidor.",
        status_code=503,
    )


def _access_token():
    credentials = Credentials.from_service_account_info(
        _load_service_account_info(),
        scopes=[GOOGLE_PLAY_SCOPE],
    )
    credentials.refresh(GoogleAuthRequest())
    return credentials.token


def _request_google_play(method, path, *, json_body=None):
    response = requests.request(
        method,
        f"{GOOGLE_PLAY_API_BASE}/{path.lstrip('/')}",
        headers={
            "Authorization": f"Bearer {_access_token()}",
            "Content-Type": "application/json",
        },
        json=json_body,
        timeout=15,
    )

    if response.status_code >= 400:
        message = f"Google Play Billing respondeu HTTP {response.status_code}."
        try:
            payload = response.json()
            details = (
                payload.get("error", {}).get("message")
                or payload.get("error_description")
                or payload.get("message")
            )
            if details:
                message = details
        except Exception:
            if response.text:
                message = response.text[:200]
        raise GooglePlayBillingError(message, status_code=502)

    if not response.text:
        return {}
    return response.json()


def fetch_subscription_purchase(purchase_token, package_name=None):
    token = str(purchase_token or "").strip()
    if not token:
        raise GooglePlayBillingError("Purchase token nao informado.", status_code=400)

    package_name = (package_name or google_play_package_name()).strip()
    if not package_name:
        raise GooglePlayBillingError(
            "GOOGLE_PLAY_PACKAGE_NAME nao configurado.",
            status_code=500,
        )

    return _request_google_play(
        "GET",
        f"applications/{package_name}/purchases/subscriptionsv2/tokens/{token}",
    )


def acknowledge_subscription(product_id, purchase_token, package_name=None):
    product_id = str(product_id or "").strip()
    token = str(purchase_token or "").strip()
    if not product_id or not token:
        raise GooglePlayBillingError(
            "Produto ou purchase token ausente para acknowledge.",
            status_code=400,
        )

    package_name = (package_name or google_play_package_name()).strip()
    _request_google_play(
        "POST",
        f"applications/{package_name}/purchases/subscriptions/{product_id}/tokens/{token}:acknowledge",
        json_body={"developerPayload": "mototracker-google-play"},
    )


def parse_google_play_subscription(payload, fallback_product_id=""):
    line_items = payload.get("lineItems") or []
    line_item = next(
        (item for item in line_items if item.get("productId") == fallback_product_id),
        line_items[0] if line_items else {},
    )

    expiry_time = _parse_google_datetime(line_item.get("expiryTime"))
    state = str(payload.get("subscriptionState") or "").strip()
    acknowledgement_state = str(payload.get("acknowledgementState") or "").strip()
    auto_renewing = bool(
        (line_item.get("autoRenewingPlan") or {}).get("autoRenewEnabled")
    )

    return {
        "state": state,
        "internal_status": _map_google_state_to_internal(state),
        "product_id": line_item.get("productId") or fallback_product_id,
        "expiry_time": expiry_time,
        "order_id": line_item.get("latestSuccessfulOrderId") or "",
        "auto_renewing": auto_renewing,
        "acknowledgement_state": acknowledgement_state,
    }


def _parse_google_datetime(value):
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _map_google_state_to_internal(state):
    if state in ACTIVE_GOOGLE_STATES:
        return "active"
    if state == "SUBSCRIPTION_STATE_CANCELED":
        return "cancelled"
    if state in PAUSED_GOOGLE_STATES:
        return "paused"
    if state == "SUBSCRIPTION_STATE_EXPIRED":
        return "expired"
    return "free"


def has_google_play_entitlement(parsed_subscription):
    status = parsed_subscription.get("internal_status")
    expiry_time = parsed_subscription.get("expiry_time")
    if status == "active":
        return True
    if status == "cancelled" and expiry_time:
        return expiry_time > datetime.now(timezone.utc)
    return False
