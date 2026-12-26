import json
import os
import signal
import time
import boto3
import psycopg2
import sentry_sdk
from prometheus_client import Counter, Histogram, start_http_server

running = True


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
        )
    except TypeError:
        sentry_sdk.init(dsn=dsn)

    sentry_sdk.set_tag("service", "worker")


def handle_sigterm(signum, frame):
    global running
    print("Received SIGTERM. Finishing current task and shutting down gracefully...")
    running = False


signal.signal(signal.SIGTERM, handle_sigterm)
signal.signal(signal.SIGINT, handle_sigterm)

init_sentry()

sqs = boto3.client("sqs", endpoint_url=os.getenv("SQS_ENDPOINT"))
QUEUE_URL = os.getenv("SQS_QUEUE_URL")
DB_URL = os.getenv("DATABASE_URL")
METRICS_PORT = int(os.getenv("METRICS_PORT", "8000"))

PAYMENTS_PROCESSED = Counter(
    "kenzup_worker_payments_total",
    "Payments processed by worker",
    ["status"],
)
PAYMENT_DURATION = Histogram(
    "kenzup_worker_payment_duration_seconds",
    "Time spent processing a payment",
)
WORKER_ERRORS = Counter(
    "kenzup_worker_errors_total",
    "Errors encountered in worker loop",
    ["stage"],
)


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
        f"({data['amount']} {data['currency']})"
    )

    with PAYMENT_DURATION.time():
        conn = psycopg2.connect(DB_URL)
        try:
            if not claim_payment(conn, payment_id):
                print(f"Payment {payment_id} already claimed or finalized; skipping.")
                return True

            # Simulate external bank/PSP latency outside DB locks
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
            WORKER_ERRORS.labels(stage="db_update").inc()
            with sentry_sdk.new_scope() as scope:
                scope.set_tag("payment_id", payment_id)
                scope.set_tag("idempotency_key", idempotency_key)
                scope.set_tag("merchant_id", merchant_id)
                sentry_sdk.capture_exception(exc)
            raise
        finally:
            conn.close()

    PAYMENTS_PROCESSED.labels(status="COMPLETED").inc()
    print(f"Payment {payment_id} marked COMPLETED.")
    return True


def main():
    start_http_server(METRICS_PORT)
    print(f"Worker started on metrics port {METRICS_PORT}. Long polling SQS...")
    while running:
        try:
            resp = sqs.receive_message(
                QueueUrl=QUEUE_URL,
                MaxNumberOfMessages=1,
                WaitTimeSeconds=5,
            )
            for msg in resp.get("Messages", []):
                try:
                    process_payment(msg["Body"])
                    sqs.delete_message(
                        QueueUrl=QUEUE_URL,
                        ReceiptHandle=msg["ReceiptHandle"],
                    )
                except Exception as exc:
                    WORKER_ERRORS.labels(stage="message_processing").inc()
                    print(f"Retrying message later: {exc}")
        except Exception as exc:
            WORKER_ERRORS.labels(stage="sqs_loop").inc()
            sentry_sdk.capture_exception(exc)
            print(f"Error in SQS loop: {exc}")
            time.sleep(2)

    sentry_sdk.flush(timeout=5)


if __name__ == "__main__":
    main()
