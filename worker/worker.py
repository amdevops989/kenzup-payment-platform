import json
import os
import signal
import time
import boto3
import psycopg2
from prometheus_client import Counter, Histogram, start_http_server

running = True


def handle_sigterm(signum, frame):
    global running
    print("Received SIGTERM. Finishing current task and shutting down gracefully...")
    running = False


signal.signal(signal.SIGTERM, handle_sigterm)
signal.signal(signal.SIGINT, handle_sigterm)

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


def process_payment(msg_body):
    data = json.loads(msg_body)
    payment_id = data["payment_id"]
    print(
        f"Processing payment {payment_id} for merchant {data['merchant_id']} "
        f"({data['amount']} {data['currency']})"
    )

    with PAYMENT_DURATION.time():
        # Simulate external bank/PSP latency
        time.sleep(1.5)

        conn = psycopg2.connect(DB_URL)
        cur = conn.cursor()
        try:
            cur.execute(
                "UPDATE payments SET status = %s WHERE payment_id = %s",
                ("COMPLETED", payment_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            WORKER_ERRORS.labels(stage="db_update").inc()
            raise
        finally:
            cur.close()
            conn.close()

    PAYMENTS_PROCESSED.labels(status="COMPLETED").inc()
    print(f"Payment {payment_id} marked COMPLETED.")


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
            messages = resp.get("Messages", [])
            for msg in messages:
                process_payment(msg["Body"])
                sqs.delete_message(
                    QueueUrl=QUEUE_URL,
                    ReceiptHandle=msg["ReceiptHandle"],
                )
        except Exception as e:
            WORKER_ERRORS.labels(stage="sqs_loop").inc()
            print(f"Error processing message: {e}")
            time.sleep(2)


if __name__ == "__main__":
    main()
