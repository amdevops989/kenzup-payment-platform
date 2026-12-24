
kenzup-mwallet/
│
├── README.md
├── Makefile
├── .env.example
├── .gitignore
│
├── apps/
│   ├── payment-api/
│   │   ├── app/
│   │   │   ├── main.py
│   │   │   ├── config.py
│   │   │   ├── database.py
│   │   │   ├── models/
│   │   │   ├── schemas/
│   │   │   ├── routes/
│   │   │   │   ├── payments.py
│   │   │   │   ├── wallets.py
│   │   │   │   └── health.py
│   │   │   ├── services/
│   │   │   │   ├── payment_service.py
│   │   │   │   ├── idempotency.py
│   │   │   │   └── outbox_service.py
│   │   │   └── observability/
│   │   ├── tests/
│   │   ├── Dockerfile
│   │   └── requirements.txt
│   │
│   ├── payment-worker/
│   │   ├── app/
│   │   │   ├── main.py
│   │   │   ├── consumer.py
│   │   │   ├── ledger_service.py
│   │   │   └── retry_handler.py
│   │   ├── tests/
│   │   └── Dockerfile
│   │
│   ├── outbox-publisher/
│   │   ├── app/
│   │   │   ├── main.py
│   │   │   └── publisher.py
│   │   └── Dockerfile
│   │
│   └── frontend/
│       ├── src/
│       ├── Dockerfile
│       └── package.json
│
├── database/
│   ├── migrations/
│   ├── init.sql
│   └── seed.sql
│
├── infrastructure/
│   ├── terraform/
│   │   ├── main.tf
│   │   ├── providers.tf
│   │   └── modules/
│   │
│   └── kind/
│       └── cluster.yaml
│
├── kubernetes/
│   ├── namespaces/
│   ├── ingress/
│   ├── storage/
│   ├── secrets/
│   └── policies/
│
├── helm/
│   └── mwallet/
│       ├── Chart.yaml
│       ├── values.yaml
│       └── templates/
│           ├── api.yaml
│           ├── worker.yaml
│           ├── publisher.yaml
│           ├── frontend.yaml
│           ├── service.yaml
│           ├── configmap.yaml
│           ├── serviceaccount.yaml
│           ├── hpa.yaml
│           └── networkpolicy.yaml
│
├── local-dev/
│   ├── docker-compose.yml
│   └── localstack/
│       └── init-sqs.sh
│
├── monitoring/
│   ├── prometheus/
│   │   └── prometheus.yml
│   ├── grafana/
│   │   └── dashboards/
│   ├── opentelemetry/
│   │   └── collector.yaml
│   └── openobserve/
│
├── .github/
│   └── workflows/
│       ├── ci.yml
│       ├── security.yml
│       └── deploy.yml
│
├── scripts/
│   ├── create-cluster.sh
│   ├── build-images.sh
│   ├── deploy.sh
│   ├── seed-data.sh
│   └── load-test.sh
│
└── docs/
    ├── architecture.md
    ├── payment-flow.md
    ├── disaster-recovery.md
    ├── security.md
    └── interview-presentation.md
