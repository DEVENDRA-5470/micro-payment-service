import httpx
import os
from dotenv import load_dotenv

load_dotenv()

ORDER_SERVICE_URL = os.getenv("ORDER_SERVICE_URL", "http://localhost:8005")


async def get_order(order_id: int, bearer_token: str) -> dict | None:
    async with httpx.AsyncClient(timeout=5.0) as client:
        try:
            resp = await client.get(
                f"{ORDER_SERVICE_URL}/api/orders/{order_id}",
                headers={"Authorization": bearer_token},
            )
            if resp.status_code == 200:
                return resp.json()
            return None
        except httpx.RequestError:
            return None


async def cancel_order(order_id: int, bearer_token: str) -> bool:
    """Compensating action when payment fails — cancels the order and
    restores stock via order-service's own Saga rollback logic."""
    async with httpx.AsyncClient(timeout=5.0) as client:
        try:
            resp = await client.post(
                f"{ORDER_SERVICE_URL}/api/orders/{order_id}/cancel",
                headers={"Authorization": bearer_token},
            )
            return resp.status_code == 200
        except httpx.RequestError:
            return False


async def confirm_order(order_id: int, bearer_token: str) -> bool:
    """Called only after a verified successful payment — moves the order
    from PENDING to CONFIRMED and triggers the cart clear on order-service."""
    async with httpx.AsyncClient(timeout=5.0) as client:
        try:
            resp = await client.post(
                f"{ORDER_SERVICE_URL}/api/orders/{order_id}/confirm",
                headers={"Authorization": bearer_token},
            )
            return resp.status_code == 200
        except httpx.RequestError:
            return False