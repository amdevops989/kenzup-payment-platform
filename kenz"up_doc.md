This demo (Kenz'Up Payment Platform) is a miniature version of a real production payment system running locally on your machine using Kind (Kubernetes in Docker) and Helm. Its goal is to show how a payment request moves safely from a user click to a finished transaction without losing data or double-charging, while automatically scaling and reporting health to Datadog.

1. All Services in This Demo (What Each One Does)
Kind (kind-kenzup-local): Your local Kubernetes cluster running inside Docker containers, simulating a real cloud cluster (with ingress-nginx and MetalLB to handle incoming network traffic).

Helm (kenzup-platform): Packages all your Kubernetes files (api, worker, ingress, hpa, service) so you can install, upgrade, and tune the whole app with one command.

FastAPI (api): The front door. It receives payment requests, checks they aren't duplicates, saves the initial state, and puts the job in a queue so the user doesn't have to wait.

Redis: Fast memory cache used for idempotency keys (preventing a user from being charged twice if they click "Pay" twice).

PostgreSQL: The main database that stores the permanent record of every payment (pending → completed).

LocalStack (SQS): A local fake version of AWS SQS (message queue). It holds payment jobs until the background worker is ready to process them.

Worker (worker): The background processor. It pulls payment jobs from SQS, does the actual processing work, and updates the payment status in PostgreSQL.

HPA (Horizontal Pod Autoscaler): Watches api CPU (70%) and memory (80%). If traffic spikes, it automatically adds more api pods; when traffic calms down, it waits 180 seconds (stabilizationWindowSeconds) before removing extra pods.

Datadog (DatadogAgent Operator in datadog namespace): Collects cluster metrics, container logs, and APM traces (automatically injected into your Python pods) and sends them to your EU dashboard (app.datadoghq.eu).

2. How a Payment Flows From Scratch (Step by Step)
Request arrives: A client sends a payment request to [http://api.kenzup.local](http://api.kenzup.local), which passes through ingress-nginx to an api pod.

Duplicate check: api checks Redis to make sure this payment ID hasn't already been processed (idempotency).

Save & queue: api writes a pending record to PostgreSQL, drops a job message into LocalStack SQS, and immediately responds to the client.

Background processing: A worker pod picks up the message from SQS, processes it asynchronously, and updates the row in PostgreSQL to completed.

Auto-scaling: If lots of requests hit api at once, HPA scales up extra api replicas—and holds them for 180s after the spike ends so they don't flap up and down.

Observability: Datadog watches the whole flow—CPU usage, replica counts, payment errors, traces, and logs—so you can spot bottlenecks or failed jobs.