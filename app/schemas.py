from pydantic import BaseModel
from decimal import Decimal
from typing import Optional


class CreatePaymentInput(BaseModel):
    order_id: int


class CreatePaymentResponse(BaseModel):
    razorpay_order_id: str
    razorpay_key_id: str
    amount: int  # Razorpay wants amount in paise (smallest currency unit)
    currency: str = "INR"
    payment_db_id: int


class VerifyPaymentInput(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str