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
