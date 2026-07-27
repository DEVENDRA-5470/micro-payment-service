from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
import razorpay
import requests as _requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import hmac
import hashlib
import os
from dotenv import load_dotenv

from . import models, schemas, order_client
from .database import engine, get_db, Base
from .auth import get_current_user_id

load_dotenv()

RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET")

razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

retry_strategy = Retry(
    total=3,
    backoff_factor=0.3,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET", "POST"],
)
adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=20, pool_maxsize=20)
razorpay_client.session.mount("https://", adapter)
razorpay_client.session.mount("http://", adapter)

limiter = Limiter(key_func=get_remote_address)

app = FastAPI(title="payment-service")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, lambda r, e: HTTPException(status_code=429, detail="Too many requests"))
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def on_startup():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/api/payments/create-order", response_model=schemas.CreatePaymentResponse)
@limiter.limit("10/minute")
async def create_payment_order(
    request: Request,
    input: schemas.CreatePaymentInput,
    user_id: int = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    auth_header = request.headers.get("Authorization")

    # Verify the order exists, belongs to this user, and is actually payable.
    # Orders sit in PENDING right after checkout — payment is what confirms them.
    order = await order_client.get_order(input.order_id, auth_header)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    if order["userId"] != user_id:
        raise HTTPException(status_code=403, detail="Not your order")
    if order["status"] != "PENDING":
        raise HTTPException(status_code=400, detail="Order is not in a payable state")

    amount_in_paise = int(float(order["totalAmount"]) * 100)

    try:
        razorpay_order = razorpay_client.order.create({
            "amount": amount_in_paise,
            "currency": "INR",
            "notes": {"order_id": str(input.order_id), "user_id": str(user_id)},
        })
    except _requests.exceptions.ConnectionError:
        raise HTTPException(status_code=503, detail="Payment gateway unreachable, please try again")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Payment gateway error: {str(e)}")

    payment = models.Payment(
        order_id=input.order_id,
        user_id=user_id,
        amount=order["totalAmount"],
        razorpay_order_id=razorpay_order["id"],
        status="CREATED",
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    return schemas.CreatePaymentResponse(
        razorpay_order_id=razorpay_order["id"],
        razorpay_key_id=RAZORPAY_KEY_ID,
        amount=amount_in_paise,
        payment_db_id=payment.id,
    )


@app.post("/api/payments/verify")
@limiter.limit("10/minute")
async def verify_payment(
    request: Request,
    input: schemas.VerifyPaymentInput,
    user_id: int = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    auth_header = request.headers.get("Authorization")

    result = await db.execute(
        select(models.Payment).where(models.Payment.razorpay_order_id == input.razorpay_order_id)
    )
    payment = result.scalar_one_or_none()
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment record not found")
    if payment.user_id != user_id:
        raise HTTPException(status_code=403, detail="Not your payment")

    generated_signature = hmac.new(
        RAZORPAY_KEY_SECRET.encode(),
        f"{input.razorpay_order_id}|{input.razorpay_payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(generated_signature, input.razorpay_signature):
        payment.status = "FAILED"
        await db.commit()
        await order_client.cancel_order(payment.order_id, auth_header)
        raise HTTPException(status_code=400, detail="Payment verification failed")

    payment.razorpay_payment_id = input.razorpay_payment_id
    payment.razorpay_signature = input.razorpay_signature
    payment.status = "SUCCESS"
    await db.commit()
    await db.refresh(payment)

    # Only now does the order actually become CONFIRMED and the cart clear —
    # this is the step that was previously missing, which let unpaid orders
    # show up as confirmed.
    confirmed = await order_client.confirm_order(payment.order_id, auth_header)
    if not confirmed:
        print(f"[WARN] Payment {payment.id} succeeded but order confirmation failed")

    return {"status": "SUCCESS", "payment_id": payment.id, "order_id": payment.order_id}


@app.get("/api/payments")
async def list_payments(
    user_id: int = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(models.Payment).where(models.Payment.user_id == user_id).order_by(models.Payment.created_at.desc())
    )
    payments = result.scalars().all()
    return [
        {
            "id": p.id,
            "order_id": p.order_id,
            "amount": float(p.amount),
            "status": p.status,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p in payments
    ]