Maintenant que le `worker` tourne bien sur `devopsflow999/kenzup-worker` et consomme SQS, vous pouvez relancer les requêtes PromQL et relier chacune d'elles à son rôle **SLI / SLO / SLA** pour le pipeline de paiement `kenzup`.

### Rappel rapide (SLI vs SLO vs SLA)

* **SLI (Indicateur) :** la métrique PromQL exacte qui mesure un comportement utile côté utilisateur.
* **SLO (Objectif) :** votre cible de fiabilité interne (ex. : 99,9 % des paiements traités en moins de 10 s).
* **SLA (Engagement) :** l'engagement contractuel/métier (souvent assorti de pénalités ou d'escalades, généralement plus souple que le SLO pour garder une marge d'alerte).

---

### 1. Requêtes à relancer et leur importance SLO / SLA

| Signal | Requête PromQL | Rôle SLO / SLA |
| --- | --- | --- |
| **Débit de complétion worker** | `sum(rate(kenzup_worker_payments_total{namespace="kenzup",status="COMPLETED"}[5m]))` | **SLI de capacité / débit :** vérifie que le consommateur vide réellement la file ; un `0` prolongé sous charge signifie un blocage du règlement même si l'`api` répond `200/202`. |
| **Volume traité sur fenêtre** | `sum(increase(kenzup_worker_payments_total{namespace="kenzup",status="COMPLETED"}[1h]))` | **Audit / réconciliation SLA :** permet de rapprocher le volume traité avec PostgreSQL ou le PSP et de valider la résorption du backlog après incident. |
| **Latence p95 du worker** | `histogram_quantile(0.95, sum by (le) (rate(kenzup_worker_payment_duration_seconds_bucket{namespace="kenzup"}[5m])))` | **SLO de latence asynchrone :** suit la traîne de traitement ; une hausse du p95 grignote le budget d'erreur avant les timeouts ou doublons. |
| **Taux d'erreur worker par étape** | `sum by (stage) (rate(kenzup_worker_errors_total{namespace="kenzup"}[5m]))` | **SLI de disponibilité & burn rate :** isole `db_update` de `sqs_loop` pour savoir si PostgreSQL ou le polling SQS consomme votre budget d'erreur. |
| **Requêtes par seconde API (RPS)** | `sum(rate(http_requests_total{namespace="kenzup",service="api"}[5m]))` | **Contexte / pondération :** pas un SLO en soi, mais pondère les ratios d'erreur et complète la cible CPU du HPA. |
| **Ratio d'erreurs 5xx API** | `sum(rate(http_requests_total{namespace="kenzup",service="api",status=~"5.."}[5m])) / clamp_min(sum(rate(http_requests_total{namespace="kenzup",service="api"}[5m])), 1)` | **SLI de disponibilité ingress :** gouverne directement le SLA uptime de l'API et alimente les alertes multi-fenêtres de burn rate. |
| **Latence p95 API** | `histogram_quantile(0.95, sum by (le, handler) (rate(http_request_duration_seconds_bucket{namespace="kenzup",service="api"}[5m])))` | **SLO de latence synchrone :** protège la réactivité d'acceptation côté checkout et évite les coupures amont. |
| **Dérive de backlog bout en bout** | `sum(rate(http_requests_total{namespace="kenzup",service="api",handler="/v1/payments",status="202"}[5m])) - sum(rate(kenzup_worker_payments_total{namespace="kenzup",status="COMPLETED"}[5m]))` | **Fraîcheur / risque SLA :** une valeur positive durable indique que l'ingestion dépasse le traitement, avant les retries `VisibilityTimeout` ou l'envoi vers `payment-dlq`. |

---

### 2. Contrôles rapides (labels et vidage SQS)

```promql
# Compteurs bruts pour vérifier l'existence des séries et les labels exacts
kenzup_worker_payments_total{namespace="kenzup"}
kenzup_worker_errors_total{namespace="kenzup"}

```

```bash
kubectl -n kenzup exec deploy/worker -c worker -- python3 -c "import os, boto3
sqs = boto3.client('sqs', endpoint_url=os.getenv('SQS_ENDPOINT'))
q = os.getenv('SQS_QUEUE_URL')
print(sqs.get_queue_attributes(QueueUrl=q, AttributeNames=['ApproximateNumberOfMessages','ApproximateNumberOfMessagesNotVisible'])['Attributes'])"

```

### 3. Ordres de grandeur utiles pour ce lab

* **Disponibilité API :** 99,9 % des requêtes hors santé hors `5xx` sur une fenêtre glissante de 30 jours.
* **Fiabilité règlement worker :** `< 0,1 %` d'erreurs `db_update` et `payment-dlq` à `0` en régime nominal.
* **Fraîcheur de traitement :** dérive de backlog ramenée `<= 0` après un pic de charge.

Si vous voulez, je peux transformer ces requêtes en `PrometheusRule` (alertes warning + burn rate) ou en panneaux Grafana prêts à importer pour `kenzup`.
