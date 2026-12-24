import json
import os
import signal
import time
import boto3
import psycopg2

running = True
##

def handle_sigterm(signum, frame):
    global running
    print("Received SIGTERM. Finishing current task and shutting down gracefully...")
    running = False


signal.signal(signal.SIGTERM, handle_sigterm)
signal.signal(signal.SIGINT, handle_sigterm)

sqs = boto3.client("sqs", endpoint_url=os.getenv("SQS_ENDPOINT"))
QUEUE_URL = os.getenv("SQS_QUEUE_URL")
DB_URL = os.getenv("DATABASE_URL")


def process_payment(msg_body):
    data = json.loads(msg_body)
    payment_id = data["payment_id"]
    print(f"Processing payment {payment_id} for merchant {data['merchant_id']} ({data['amount']} {data['currency']})")

    # Simulate external bank/PSP latency
    time.sleep(1.5)

    conn = psycopg2.connect(DB_URL)
    cur = conn.cursor()
    cur.execute("UPDATE payments SET status = %s WHERE payment_id = %s", ("COMPLETED", payment_id))
    conn.commit()
    cur.close()
    conn.close()
    print(f"Payment {payment_id} marked COMPLETED.")


def main():
    print("Worker started. Long polling SQS...")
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
            print(f"Error processing message: {e}")
            time.sleep(2)


if __name__ == "__main__":
    main()
##