# KENZUP_PAYMENT_PLATFROM

## tests 

curl -X POST http://localhost:8000/v1/payments \   
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: order-casa-1002" \
  -d '{"merchant_id": "marjane-casa-01", "amount": 250.00, "currency": "MAD"}'

  helm
  ingress istio !!
  hpa karpenter 
  cicd: githubactions build scan test tag deploy + code magic 
  sqs postgres redis
  monitoring: datadog grafana openObserve Sentry
  terraform


  ## using kind for local test

  # For AMD64 / x86_64
[ $(uname -m) = x86_64 ] && curl -Lo ./kind https://kind.sigs.k8s.io/dl/v0.33.0/kind-linux-amd64
# For ARM64
[ $(uname -m) = aarch64 ] && curl -Lo ./kind https://kind.sigs.k8s.io/dl/v0.33.0/kind-linux-arm64
chmod +x ./kind
sudo mv ./kind /usr/local/bin/kind


## creating the cluster with 2 worker nodes
kind create cluster --config kind-kenzup.yaml
kubectl cluster-info --context kind-kenzup-local
kubectl get nodes --show-labels

Ports: 8080 / 8443 on localhost map to the control-plane node for ingress-nginx, keeping your local Docker Compose services untouched.

Node pools: kenzup.io/pool=api and kenzup.io/pool=worker match the nodeSelector / topologySpreadConstraints you'll wire into your Helm values.yaml next.

## 1. installing the ingress

kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/main/deploy/static/provider/kind/deploy.yaml

kubectl wait --namespace ingress-nginx \
  --for=condition=ready pod \
  --selector=app.kubernetes.io/component=controller \
  --timeout=120s

# 2. Install metrics-server (Required for HPA)

helm repo add metrics-server https://kubernetes-sigs.github.io/metrics-server/
helm repo update

helm upgrade --install metrics-server metrics-server/metrics-server \
  --namespace kube-system \
  --set args="{--kubelet-insecure-tls}"

kubectl -n kube-system rollout status deployment/metrics-server --timeout=120s
kubectl top nodes
## metallb

docker network inspect kind --format '{{range .IPAM.Config}}{{.Subnet}} {{.Gateway}}{{end}}'

kubectl apply -f https://raw.githubusercontent.com/metallb/metallb/v0.14.8/config/manifests/metallb-native.yaml
kubectl -n metallb-system rollout status deploy/controller --timeout=180s
kubectl -n metallb-system rollout status ds/speaker --timeout=180s

add config : 
apiVersion: metallb.io/v1beta1
kind: IPAddressPool
metadata:
  name: kind-pool
  namespace: metallb-system
spec:
  addresses:
    - 172.18.255.200-172.18.255.210
---
apiVersion: metallb.io/v1beta1
kind: L2Advertisement
metadata:
  name: kind-l2
  namespace: metallb-system

  apply it 

sudo nano /etc/hosts
172.18.255.200 api.kenzup.local

curl -i http://api.kenzup.local/docs
# 3 Build & Load Your Local Images into Kind

TAG="local-$(git rev-parse --short HEAD 2>/dev/null || echo dev)"

docker build -t kenzup/frontend:${TAG} -f frontend/Dockerfile frontend
docker build -t kenzup/api:${TAG}      -f api/Dockerfile api
docker build -t kenzup/worker:${TAG}   -f worker/Dockerfile worker

kind load docker-image \
  kenzup/frontend:${TAG} \
  kenzup/api:${TAG} \
  kenzup/worker:${TAG} \
  --name kenzup-local

## installing deps : 

helm repo add localstack https://localstack.github.io/helm-charts
helm repo add bitnami https://charts.bitnami.com/bitnami
helm repo update


helm upgrade --install postgres bitnami/postgresql \
  --namespace kenzup --create-namespace \
  --set auth.username=payuser \
  --set auth.password=paypassword \
  --set auth.database=payments_db \
  --set primary.persistence.enabled=false \
  --wait

helm upgrade --install redis bitnami/redis \
  --namespace kenzup \
  --set architecture=standalone \
  --set auth.enabled=false \
  --set master.persistence.enabled=false \
  --wait

## localstack k8s/localstack.yaml

kubectl -n kenzup create configmap localstack-init-sqs \
  --from-file=init-sqs.sh=./init-sqs.sh \
  --dry-run=client -o yaml | kubectl apply -f -

LS_TOKEN=$(grep -E '^LOCALSTACK_AUTH_TOKEN=' .env | cut -d '=' -f2- | tr -d '"' | tr -d "'")
kubectl -n kenzup create secret generic localstack-auth \
  --from-literal=LOCALSTACK_AUTH_TOKEN="${LS_TOKEN}" \
  --dry-run=client -o yaml | kubectl apply -f -
unset LS_TOKEN

## check 
> kubectl -n kenzup get secret localstack-auth -o jsonpath='{.data.LOCALSTACK_AUTH_TOKEN}' | base64 -d | wc -c        

kubectl -n kenzup get secret localstack-auth -o jsonpath='{.data.LOCALSTACK_AUTH_TOKEN}' | base64 -d | wc -c
kubectl -n kenzup logs deploy/localstack --tail=80 | grep -iE "sqs-init|ready|token|error" || true
kubectl -n kenzup exec deploy/localstack -- awslocal sqs list-queues





 ## make post
  curl -i -X POST http://api.kenzup.local/v1/payments \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: kenzup-test-001" \
  -d '{"wallet_id":"w-1","merchant_id":"m-1","amount":100,"currency":"MAD"}'
# check status with id 
  curl -s http://api.kenzup.local/v1/payments/e44fe393-4c2a-4d97-975c-d514b65eddcd
## check postgres db 
  kubectl -n kenzup exec postgres-postgresql-0 -- env PGPASSWORD=paypassword \
  psql -U payuser -d payments_db -c "SELECT payment_id, idempotency_key, amount, currency, status FROM payments;"
  
## 100 requests burst stress
RUN_ID=$(date +%s)

seq 1 100 | xargs -P 15 -I{} curl -sS -o /dev/null -w "%{http_code}\n" \
  -X POST "http://api.kenzup.local/v1/payments" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: kenzup-${RUN_ID}-{}" \
  -d '{"wallet_id":"w-1","merchant_id":"m-1","amount":100,"currency":"MAD"}' \
  | sort | uniq -c


  ## HELM 


Why use both commands in CI/CD?
Helm Chart

Chart.yaml + values.yaml + templates/

Step 1: helm lint

Checks chart structure and common errors

Step 2: helm template

Checks whether templates can be rendered

Both successful
Continue CI/CD pipeline

Proceed to deployment validation or Helm upgrade

helm lint ./helm/kenzup-platform
helm upgrade --install kenzup-platform ./helm/kenzup-platform \
  --namespace kenzup --dry-run --debug | head -n 40

helm upgrade --install kenzup-platform ./helm/kenzup-platform --namespace kenzup --wait

helm template kenzup-platform ./helm/kenzup-platform \
  --namespace kenzup \
  --set ingress.enabled=true \
  -s templates/ingress.yaml

helm lint ./helm/kenzup-platform

helm upgrade --install kenzup-platform ./helm/kenzup-platform \
  --namespace kenzup \
  --set ingress.enabled=true \
  --wait

helm lint ./helm/kenzup-platform                                      
helm upgrade --install kenzup-platform ./helm/kenzup-platform \                           
  --namespace kenzup \
  --set ingress.enabled=true \
  --set autoscaling.enabled=true \
  --wait

helm upgrade --install kenzup-platform ./helm/kenzup-platform \
  --namespace kenzup \
  --set ingress.enabled=true \
  --set autoscaling.enabled=true \
  --wait
kubectl -n kenzup describe hpa kenzup-api-hpa

## debuging the worker and sqs  ::::!!!! ##
kubectl -n kenzup exec deploy/worker -c worker -- python3 -c "import os, boto3
sqs = boto3.client('sqs', endpoint_url=os.getenv('SQS_ENDPOINT'))
q = os.getenv('SQS_QUEUE_URL')
print(sqs.get_queue_attributes(QueueUrl=q, AttributeNames=['ApproximateNumberOfMessages','ApproximateNumberOfMessagesNotVisible','RedrivePolicy'])['Attributes'])"


## grafana password 
kubectl -n monitoring get secret kube-prometheus-stack-grafana -o jsonpath="{.data.admin-password}" | base64 --decode ; echo

## kiali 
helm upgrade --install kiali-server kiali/kiali-server \
  --namespace istio-system \
  --create-namespace \
  --set auth.strategy=anonymous \
  --set deployment.logger.log_level=info \
  --set external_services.prometheus.url="http://kube-prometheus-stack-prometheus.monitoring:9090" \
  --set external_services.grafana.enabled=true \
  --set external_services.grafana.in_cluster_url="http://kube-prometheus-stack-grafana.monitoring:80" \
  --set external_services.grafana.url="http://localhost:3000"

## loki

  helm upgrade --install loki grafana-community/loki \                                    
  --namespace monitoring \
  --create-namespace \
  -f loki-values.yaml

helm show chart oci://ghcr.io/grafana/helm-charts/alloy

cat <<'EOF' > alloy-values.yaml
alloy:
  configMap:
    content: |
      discovery.kubernetes "pods" {
        role = "pod"
        namespaces { names = ["kenzup", "istio-system"] }
      }

      discovery.relabel "kenzup_logs" {
        targets = discovery.kubernetes.pods.targets
        rule {
          source_labels = ["__meta_kubernetes_namespace"]
          target_label  = "namespace"
        }
        rule {
          source_labels = ["__meta_kubernetes_pod_name"]
          target_label  = "pod"
        }
        rule {
          source_labels = ["__meta_kubernetes_pod_container_name"]
          target_label  = "container"
        }
      }

      loki.source.kubernetes "pods" {
        targets    = discovery.relabel.kenzup_logs.output
        forward_to = [loki.write.default.receiver]
      }

      loki.write "default" {
        endpoint {
          url = "http://loki.monitoring.svc.cluster.local:3100/loki/api/v1/push"
        }
      }
EOF

helm upgrade --install alloy oci://ghcr.io/grafana/helm-charts/alloy \
  --namespace monitoring \
  --create-namespace \
  -f alloy-values.yaml

  it works nicely 

## keda

helm repo add kedacore https://kedacore.github.io/charts
helm repo update

helm upgrade --install keda kedacore/keda \
  --namespace keda \
  --create-namespace \
  --wait

## stoping kind
stoping and restarting kind cluster

docker ps --filter "label=io.x-k8s.kind.cluster=kenzup-local" --format "{{.Names}}"
docker stop $(docker ps -q --filter "label=io.x-k8s.kind.cluster=kenzup-local")
docker start $(docker ps -aq --filter "label=io.x-k8s.kind.cluster=kenzup-local")
# Pause
docker pause $(docker ps -q --filter "label=io.x-k8s.kind.cluster=kenzup-local")

# Resume
docker unpause $(docker ps -q --filter "label=io.x-k8s.kind.cluster=kenzup-local")


## argocd : 
kubectl config use-context kind-kenzup-local
kubectl create namespace argocd
kubectl apply -n argocd --server-side --force-conflicts \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml

kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath="{.data.password}" | base64 -d && echo


## istio
curl -L https://istio.io/downloadIstio | sh -
cd istio-*
export PATH="$PWD/bin:$PATH"

kubectl config use-context kind-kenzup-local
istioctl install --set profile=demo -y

kubectl label namespace kenzup istio-injection=enabled --overwrite


## monitoring 

kubectl config use-context kind-kenzup-local
kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -

helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  --namespace monitoring \
  -f monitoring-values.yaml \
  --wait

## istio helm 

kubectl config use-context kind-kenzup-local
helm repo add istio https://istio-release.storage.googleapis.com/charts
helm repo update


## fixed
  cd ~/istio-1.32.2
istioctl install --set profile=demo \
  --set hub=docker.io/istio \
  --set tag=1.32.2 \
  -y

  ## prometheus


 helm upgrade --install prometheus prometheus-community/prometheus \
--namespace monitoring \
-f k8s/prometheus-values.yaml

helm upgrade --install grafana prometheus-community/prometheus \
--namespace monitoring \
-f k8s/prometheus-values.yaml