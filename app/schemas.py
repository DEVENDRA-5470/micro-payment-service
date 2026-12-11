from pydantic import BaseModel, Field


class CreatePaymentInput(BaseModel):
    # Amount is NOT accepted from the client - it's read from order-service (prevents price tampering)
    order_id: int = Field(gt=0)


class CreatePaymentResponse(BaseModel):
    razorpay_order_id: str
    razorpay_key_id: str          # public key id (safe for the browser); the key SECRET never leaves the server
    amount: int                   # paise (smallest currency unit), integer - never float
    currency: str = "INR"
    payment_db_id: int


class VerifyPaymentInput(BaseModel):
    # Razorpay ids look like "order_XXXX" / "pay_XXXX"; signature is a 64-char hex HMAC-SHA256
    razorpay_order_id: str = Field(min_length=7, max_length=64, pattern=r"^order_[A-Za-z0-9]+$")
    razorpay_payment_id: str = Field(min_length=5, max_length=64, pattern=r"^pay_[A-Za-z0-9]+$")
    razorpay_signature: str = Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]{64}$")