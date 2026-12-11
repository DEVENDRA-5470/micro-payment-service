import os

import httpx
from dotenv import load_dotenv

load_dotenv()


class OrderServiceError(Exception):
    """order-service didn't give a usable answer.
    status = HTTP status from order-service, or 0 = no response (timeout/network) -> outcome UNKNOWN."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _require(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} environment variable is not set")
    return value


# No localhost default: a missing URL stops the container at startup.
ORDER_SERVICE_URL = _require("ORDER_SERVICE_URL").strip().rstrip("/")

# Shared secret with order-service (its INTERNAL_API_KEY). Needed for /confirm and payment_failed cancels.
# NOT stripped: both services must use byte-identical values from the same secret.
ORDER_INTERNAL_KEY = _require("ORDER_INTERNAL_KEY")

# One pooled client for the process. order-service is Spring Boot: allow for a 10-20 s cold start.
_client = httpx.AsyncClient(
    base_url=ORDER_SERVICE_URL,
    timeout=httpx.Timeout(30.0, connect=5.0),
)


async def _send(method: str, path: str, bearer_token: str,
                internal: bool = False, params: dict | None = None) -> httpx.Response:
    headers = {"Authorization": bearer_token}
    if internal:
        headers["X-Internal-Key"] = ORDER_INTERNAL_KEY
    try:
        return await _client.request(method, path, headers=headers, params=params)
    except httpx.RequestError as e:
        raise OrderServiceError(0, f"order-service unreachable: {type(e).__name__}") from e


async def get_order(order_id: int, bearer_token: str) -> dict | None:
    """The order as this user sees it, or None if it doesn't exist / isn't theirs
    (order-service answers 404 for both). Outages raise OrderServiceError."""
    resp = await _send("GET", f"/api/orders/{order_id}", bearer_token)
    if resp.status_code == 200:
        return resp.json()
    if resp.status_code == 404:
        return None
    raise OrderServiceError(resp.status_code, f"order-service returned HTTP {resp.status_code}")


async def confirm_order(order_id: int, bearer_token: str) -> bool:
    """Call ONLY after the Razorpay signature has been verified.

    True  -> order is CONFIRMED (now, or already by an earlier attempt: safe to call twice).
    False -> order exists but can't be confirmed (e.g. CANCELLED): money taken, needs REFUND.
    Raises OrderServiceError -> outcome unknown (timeout/outage): retry later, do NOT refund.
    """
    resp = await _send("POST", f"/api/orders/{order_id}/confirm", bearer_token, internal=True)
    if resp.status_code == 200:
        return True
    if resp.status_code == 409:
        # Not PENDING any more - an earlier attempt may already have confirmed it
        order = await get_order(order_id, bearer_token)
        return bool(order) and order.get("status") == "CONFIRMED"
    raise OrderServiceError(resp.status_code, f"order-service /confirm returned HTTP {resp.status_code}")


async def cancel_order(order_id: int, bearer_token: str) -> bool:
    """Compensation when payment fails: order -> PAYMENT_FAILED, stock restored by order-service.

    True  -> cancelled now.
    False -> already not cancellable (already CONFIRMED / CANCELLED): nothing to undo.
    Raises OrderServiceError -> outcome unknown: retry later.
    """
    resp = await _send("POST", f"/api/orders/{order_id}/cancel", bearer_token,
                       internal=True, params={"reason": "payment_failed"})
    if resp.status_code == 200:
        return True
    if resp.status_code == 409:
        return False
    raise OrderServiceError(resp.status_code, f"order-service /cancel returned HTTP {resp.status_code}")


async def close() -> None:
    await _client.aclose()