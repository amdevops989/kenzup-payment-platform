from contextlib import asynccontextmanager
import atexit
import json
import os
import queue
import threading
import time
import urllib.error
import urllib.request
import uuid
from typing import Iterable, Optional

import boto3
import psycopg2
from psycopg2 import errors as pg_errors
from pydantic import BaseModel, Field
import redis
import sentry_sdk
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.starlette import StarletteIntegration


class _DatadogMetrics:
    def __init__(self, service: str, batch_size: int = 50, flush_interval: float = 2.0) -> None:
        self.service = service
        self.env = os.getenv("DD_ENV", "local")
        self.version = os.getenv("DD_VERSION", "0.1.0")
        self.host = os.getenv("DD_HOSTNAME", "kind-kenzup-local-2")
        self.site = os.getenv("DD_SITE", "datadoghq.eu").strip()
        self.api_key = os.getenv("DD_API_KEY", "").strip()
        self.timeout = float(os.getenv("DD_METRICS_TIMEOUT", "5.0"))
        self.batch_size = batch_size
        self.flush_interval = flush_interval
        self._queue: queue.Queue[dict] = queue.Queue(maxsize=5000)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        if self.api_key:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
            atexit.register(self.close)

    def _tags(self, extra: Optional[Iterable[str]] = None) -> list[str]:
        tags = [f"env:{self.env}", f"service:{self.service}", f"version:{self.version}"]
        if extra:
            tags.extend(extra)
        return tags

    def _push(self, metric: str, mtype: int, value: float, tags: Optional[Iterable[str]] = None) -> None:
        if not self.api_key:
            return
        item = {
            "metric": metric,
            "type": mtype,
            "points": [{"timestamp": int(time.time()), "value": float(value)}],
            "resources": [{"name": self.host, "type": "host"}],
            "tags": self._tags(tags),
        }
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            print(f"[datadog-metrics] dropped {metric}", flush=True)

    def increment(self, metric: str, value: float = 1.0, tags: Optional[Iterable[str]] = None) -> None:
        self._push(metric, 1, value, tags)

    def gauge(self, metric: str, value: float, tags: Optional[Iterable[str]] = None) -> None:
        self._push(metric, 3, value, tags)

    def distribution(self, metric: str, value: float, tags: Optional[Iterable[str]] = None) -> None:
        self._push(metric, 3, value, tags)

    def _post(self, batch: list[dict]) -> None:
        url = f"https://api.{self.site}/api/v2/series"
        req = urllib.request.Request(
            url=url,
            data=json.dumps({"series": batch}).encode("utf-8"),
            method="POST",
            headers={"DD-API-KEY": self.api_key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                resp.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            print(f"[datadog-metrics] flush failed ({len(batch)}): {exc}", flush=True)

    def _loop(self) -> None:
        batch: list[dict] = []
        last = time.monotonic()
        while not self._stop.is_set() or not self._queue.empty():
            wait = max(0.05, self.flush_interval - (time.monotonic() - last))
            try:
                batch.append(self._queue.get(timeout=wait))
            except queue.Empty:
                pass
            now = time.monotonic()
            if batch and (len(batch) >= self.batch_size or (now - last) >= self.flush_interval or self._stop.is_set()):
                self._post(batch)
                batch = []
                last = now
        if batch:
            self._post(batch)

    def flush(self) -> None:
        batch: list[dict] = []
        while not self._queue.empty():
            try:
                batch.append(self._queue.get_nowait())
            except queue.Empty:
                break
        if batch:
            self._post(batch)

    def close(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=self.timeout + 1.0)
        self.flush()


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
            sentry_sdk.init(dsn=dsn, environment=environment, traces_sample_rate=traces_sample_rate)
        except TypeError:
            sentry_sdk.init(dsn=dsn)
    sentry_sdk.set_tag("service", "api")


init_sentry()

metrics = _DatadogMetrics(service=os.getenv("DD_SERVICE", "kenzup-api"))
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
        metrics.flush()
        sentry_sdk.flush(timeout=2)


app = FastAPI(title="KenzUp Local Payment API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def record_datadog_http_metrics(request: Request, call_next):
    start = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        tags = [f"method:{request.method}", f"path:{request.url.path}", f"status:{status_code}"]
        metrics.increment("kenzup.api.http.requests", value=1, tags=tags)
        metrics.distribution("kenzup.api.http.duration_ms", elapsed_ms, tags=tags)


@app.get("/health/live")
def liveness():
    return {"status": "alive"}


@app.get("/health/ready")
def readiness():
    try:
        r.ping()
        return {"status": "ready"}
    except Exception as exc:
        metrics.increment("kenzup.api.readiness.failures", value=1)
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
        metrics.increment("kenzup.api.payments.idempotent_hits", value=1)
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
            (payment_id, idempotency_key, payload.merchant_id, payload.amount, payload.currency, "PENDING"),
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
            metrics.increment("kenzup.api.payments.conflicts", value=1)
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
        metrics.increment("kenzup.api.payments.idempotent_hits", value=1)
        return existing_event
    except Exception as exc:
        conn.rollback()
        metrics.increment("kenzup.api.payments.errors", value=1, tags=["stage:db_insert"])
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
        metrics.increment("kenzup.api.payments.errors", value=1, tags=["stage:sqs_enqueue"])
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("payment_id", payment_id)
            scope.set_tag("idempotency_key", idempotency_key)
            sentry_sdk.capture_exception(exc)
        raise HTTPException(status_code=503, detail=f"Failed to enqueue payment: {exc}")

    r.setex(cache_key, 86400, json.dumps(event))
    metrics.increment("kenzup.api.payments.created", value=1, tags=[f"currency:{payload.currency}"])
    metrics.gauge("kenzup.api.payments.last_amount", payload.amount, tags=[f"currency:{payload.currency}"])
    return event
```[cite: 1]

### 2. Worker Service — Single File: `worker/worker.py`

```python
import atexit
import json
import os
import queue
import signal
import threading
import time
import urllib.error
import urllib.request
from typing import Iterable, Optional

import boto3
import psycopg2
import sentry_sdk

running = True


class _DatadogMetrics:
    def __init__(self, service: str, batch_size: int = 50, flush_interval: float = 2.0) -> None:
        self.service = service
        self.env = os.getenv("DD_ENV", "local")
        self.version = os.getenv("DD_VERSION", "0.1.0")
        self.host = os.getenv("DD_HOSTNAME", "kind-kenzup-local-2")
        self.site = os.getenv("DD_SITE", "datadoghq.eu").strip()
        self.api_key = os.getenv("DD_API_KEY", "").strip()
        self.timeout = float(os.getenv("DD_METRICS_TIMEOUT", "5.0"))
        self.batch_size = batch_size
        self.flush_interval = flush_interval
        self._queue: queue.Queue[dict] = queue.Queue(maxsize=5000)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        if self.api_key:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
            atexit.register(self.close)

    def _tags(self, extra: Optional[Iterable[str]] = None) -> list[str]:
        tags = [f"env:{self.env}", f"service:{self.service}", f"version:{self.version}"]
        if extra:
            tags.extend(extra)
        return tags

    def _push(self, metric: str, mtype: int, value: float, tags: Optional[Iterable[str]] = None) -> None:
        if not self.api_key:
            return
        item = {
            "metric": metric,
            "type": mtype,
            "points": [{"timestamp": int(time.time()), "value": float(value)}],
            "resources": [{"name": self.host, "type": "host"}],
            "tags": self._tags(tags),
        }
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            print(f"[datadog-metrics] dropped {metric}", flush=True)

    def increment(self, metric: str, value: float = 1.0, tags: Optional[Iterable[str]] = None) -> None:
        self._push(metric, 1, value, tags)

    def distribution(self, metric: str, value: float, tags: Optional[Iterable[str]] = None) -> None:
        self._push(metric, 3, value, tags)

    def _post(self, batch: list[dict]) -> None:
        url = f"https://api.{self.site}/api/v2/series"
        req = urllib.request.Request(
            url=url,
            data=json.dumps({"series": batch}).encode("utf-8"),
            method="POST",
            headers={"DD-API-KEY": self.api_key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                resp.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            print(f"[datadog-metrics] flush failed ({len(batch)}): {exc}", flush=True)

    def _loop(self) -> None:
        batch: list[dict] = []
        last = time.monotonic()
        while not self._stop.is_set() or not self._queue.empty():
            wait = max(0.05, self.flush_interval - (time.monotonic() - last))
            try:
                batch.append(self._queue.get(timeout=wait))
            except queue.Empty:
                pass
            now = time.monotonic()
            if batch and (len(batch) >= self.batch_size or (now - last) >= self.flush_interval or self._stop.is_set()):
                self._post(batch)
                batch = []
                last = now
        if batch:
            self._post(batch)

    def flush(self) -> None:
        batch: list[dict] = []
        while not self._queue.empty():
            try:
                batch.append(self._queue.get_nowait())
            except queue.Empty:
                break
        if batch:
            self._post(batch)

    def close(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=self.timeout + 1.0)
        self.flush()


def init_sentry() -> None:
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        return
    environment = os.getenv("SENTRY_ENVIRONMENT", "kind-kenzup-local-2")
    traces_sample_rate = float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.2"))
    try:
        sentry_sdk.init(dsn=dsn, environment=environment, traces_sample_rate=traces_sample_rate)
    except TypeError:
        sentry_sdk.init(dsn=dsn)
    sentry_sdk.set_tag("service", "worker")


def handle_sigterm(signum, frame):
    global running
    print("Received SIGTERM. Finishing current task and shutting down gracefully...", flush=True)
    running = False


signal.signal(signal.SIGTERM, handle_sigterm)
signal.signal(signal.SIGINT, handle_sigterm)

init_sentry()

metrics = _DatadogMetrics(service=os.getenv("DD_SERVICE", "kenzup-worker"))
sqs = boto3.client("sqs", endpoint_url=os.getenv("SQS_ENDPOINT"))
QUEUE_URL = os.getenv("SQS_QUEUE_URL")
DB_URL = os.getenv("DATABASE_URL")


def claim_payment(conn, payment_id: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE payments
            SET status = 'PROCESSING'
            WHERE payment_id = %s AND status = 'PENDING'
            RETURNING payment_id
            """,
            (payment_id,),
        )
        claimed = cur.fetchone() is not None
    conn.commit()
    return claimed


def process_payment(msg_body: str) -> bool:
    data = json.loads(msg_body)
    payment_id = data["payment_id"]
    idempotency_key = data.get("idempotency_key", "")
    merchant_id = data.get("merchant_id", "")

    print(
        f"Processing payment {payment_id} for merchant {merchant_id} "
        f"({data['amount']} {data['currency']})",
        flush=True,
    )

    start = time.perf_counter()
    conn = psycopg2.connect(DB_URL)
    try:
        if not claim_payment(conn, payment_id):
            print(f"Payment {payment_id} already claimed or finalized; skipping.", flush=True)
            metrics.increment("kenzup.worker.payments.total", value=1, tags=["status:skipped"])
            return True

        time.sleep(1.5)

        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE payments
                SET status = 'COMPLETED'
                WHERE payment_id = %s AND status = 'PROCESSING'
                """,
                (payment_id,),
            )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        metrics.increment("kenzup.worker.errors.total", value=1, tags=["stage:db_update"])
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("payment_id", payment_id)
            scope.set_tag("idempotency_key", idempotency_key)
            scope.set_tag("merchant_id", merchant_id)
            sentry_sdk.capture_exception(exc)
        raise
    finally:
        conn.close()
        duration_ms = (time.perf_counter() - start) * 1000.0
        metrics.distribution("kenzup.worker.payment.duration_ms", duration_ms)

    metrics.increment("kenzup.worker.payments.total", value=1, tags=["status:completed"])
    print(f"Payment {payment_id} marked COMPLETED.", flush=True)
    return True


def main():
    print("Worker started (Datadog metrics enabled, no Prometheus). Long polling SQS...", flush=True)
    while running:
        try:
            resp = sqs.receive_message(QueueUrl=QUEUE_URL, MaxNumberOfMessages=1, WaitTimeSeconds=5)
            for msg in resp.get("Messages", []):
                try:
                    process_payment(msg["Body"])
                    sqs.delete_message(QueueUrl=QUEUE_URL, ReceiptHandle=msg["ReceiptHandle"])
                except Exception as exc:
                    metrics.increment("kenzup.worker.errors.total", value=1, tags=["stage:message_processing"])
                    print(f"Retrying message later: {exc}", flush=True)
        except Exception as exc:
            metrics.increment("kenzup.worker.errors.total", value=1, tags=["stage:sqs_loop"])
            sentry_sdk.capture_exception(exc)
            print(f"Error in SQS loop: {exc}", flush=True)
            time.sleep(2)

    metrics.close()
    sentry_sdk.flush(timeout=5)


if __name__ == "__main__":
    main()
```[cite: 2]
