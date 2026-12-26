from contextlib import asynccontextmanager
import json
import os
import uuid
import boto3
import psycopg2
import redis
import sentry_sdk
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from psycopg2 import errors as pg_errors
from pydantic import BaseModel, Field
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration


def init_sentry() -> None:
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        return

    environment = os.getenv("SENTRY_ENVIRONMENT", "kind-kenzup-local-2")
    traces_sample_rate = float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.2"))

    try:
        sentry_sdk.init(
            dsn=dsn,
            environment=environment,
            traces_sample_rate=traces_sample_rate,
            integrations=[
                StarletteIntegration(failed_request_status_codes=set(range(500, 600))),
                FastApiIntegration(failed_request_status_codes=set(range(500, 600))),
            ],
        )
    except TypeError:
        try:
            sentry_sdk.init(
                dsn=dsn,
                environment=environment,
                traces_sample_rate=traces_sample_rate,
            )
        except TypeError:
            sentry_sdk.init(dsn=dsn)

    sentry_sdk.set_tag("service", "api")


init_sentry()

r = redis.from_url(os.getenv("REDIS_URL"), decode_responses=True)
sqs = boto3.client("sqs", endpoint_url=os.getenv("SQS_ENDPOINT"))
QUEUE_URL = os.getenv("SQS_QUEUE_URL")
DB_URL = os.getenv("DATABASE_URL")


class PaymentRequest(BaseModel):
    merchant_id: str
    amount: float = Field(gt=0)
    currency: str = "MAD"


def _init_db() -> None:
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    try:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                payment_id UUID PRIMARY KEY,
                idempotency_key VARCHAR(128) UNIQUE NOT NULL,
                merchant_id VARCHAR(64) NOT NULL,
                amount NUMERIC(12, 2) NOT NULL,
                currency VARCHAR(10) NOT NULL,
                status VARCHAR(32) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        conn.commit()
    finally:
        cur.close()
        conn.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _init_db()
    try:
        yield
    finally:
        sentry_sdk.flush(timeout=2)


app = FastAPI(title="KenzUp Local Payment API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)


@app.get("/health/live")
def liveness():
    return {"status": "alive"}


@app.get("/health/ready")
def readiness():
    try:
        r.ping()
        return {"status": "ready"}
    except Exception as exc:
        sentry_sdk.capture_exception(exc)
        raise HTTPException(status_code=503, detail="Redis unavailable")


@app.get("/v1/payments/{payment_id}")
def get_payment(payment_id: str):
    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT payment_id, idempotency_key, merchant_id, amount, currency, status
            FROM payments
            WHERE payment_id = %s
            """,
            (payment_id,),
        )
        row = cur.fetchone()
    finally:
        cur.close()
        conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Payment not found")

    return {
        "payment_id": str(row[0]),
        "idempotency_key": row[1],
        "merchant_id": row[2],
        "amount": float(row[3]),
        "currency": row[4],
        "status": row[5],
    }


@app.post("/v1/payments", status_code=202)
def create_payment(
    payload: PaymentRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
):
    cache_key = f"idem:{idempotency_key}"
    existing = r.get(cache_key)
    if existing:
        return json.loads(existing)

    payment_id = str(uuid.uuid4())
    event = {
        "payment_id": payment_id,
        "idempotency_key": idempotency_key,
        "merchant_id": payload.merchant_id,
        "amount": payload.amount,
        "currency": payload.currency,
        "status": "PENDING",
    }

    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO payments (payment_id, idempotency_key, merchant_id, amount, currency, status)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                payment_id,
                idempotency_key,
                payload.merchant_id,
                payload.amount,
                payload.currency,
                "PENDING",
            ),
        )
        conn.commit()
    except pg_errors.UniqueViolation:
        conn.rollback()
        cur.execute(
            """
            SELECT payment_id, idempotency_key, merchant_id, amount, currency, status
            FROM payments
            WHERE idempotency_key = %s
            """,
            (idempotency_key,),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=409, detail="Idempotency conflict")
        existing_event = {
            "payment_id": str(row[0]),
            "idempotency_key": row[1],
            "merchant_id": row[2],
            "amount": float(row[3]),
            "currency": row[4],
            "status": row[5],
        }
        r.setex(cache_key, 86400, json.dumps(existing_event))
        return existing_event
    except Exception as exc:
        conn.rollback()
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("payment_id", payment_id)
            scope.set_tag("idempotency_key", idempotency_key)
            sentry_sdk.capture_exception(exc)
        raise
    finally:
        cur.close()
        conn.close()

    try:
        sqs.send_message(QueueUrl=QUEUE_URL, MessageBody=json.dumps(event))
    except Exception as exc:
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("payment_id", payment_id)
            scope.set_tag("idempotency_key", idempotency_key)
            sentry_sdk.capture_exception(exc)
        raise HTTPException(status_code=503, detail=f"Failed to enqueue payment: {exc}")

    r.setex(cache_key, 86400, json.dumps(event))
    return event
