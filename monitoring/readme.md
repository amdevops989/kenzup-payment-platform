Here is the full, clean, from-scratch installation for your **`kind-kenzup-local-2`** observability stack with all fixes already baked in:

* **Datadog** via Datadog Operator + `DatadogAgent` (`v2alpha1`) on `datadoghq.eu` with `DD_HOSTNAME` mapped to `spec.nodeName`
* **OpenObserve standalone** in the `openobserve` namespace (`openobserve-openobserve-standalone`)
* **Fluent Bit** in `monitoring` using the working raw `DaemonSet` + `ConfigMap` (`fluent-bit-config` + `parsers.conf`, RBAC, `openobserve-auth` Secret, and `openobserve-openobserve-standalone.openobserve.svc.cluster.local:5080`)
* **Grafana** in `monitoring`
* **Sentry SaaS** via Kubernetes Secret (no self-hosted Sentry in the cluster)



### 1. Create the `kind` Cluster (`kenzup-local-2`)

Save as `kind-kenzup-local-2.yaml`:

```yaml
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
name: kenzup-local-2
nodes:
  - role: control-plane
    kubeadmConfigPatches:
      - |
        kind: InitConfiguration
        nodeRegistration:
          kubeletExtraArgs:
            node-labels: "ingress-ready=true"
    labels:
      kenzup.io/pool: all-in-one
      topology.kubernetes.io/zone: local-a
    extraPortMappings:
      - containerPort: 80
        hostPort: 8080
        protocol: TCP
      - containerPort: 443
        hostPort: 8443
        protocol: TCP

```

```bash
kind delete cluster --name kenzup-local-2 2>/dev/null || true
kind create cluster --config kind-kenzup-local-2.yaml
kubectl cluster-info --context kind-kenzup-local-2

```

### 2. Namespaces & Secrets

```bash
kubectl create namespace datadog
kubectl create namespace monitoring
kubectl create namespace openobserve

# Datadog EU API key (no trailing newline)
export DD_API_KEY="YOUR_EU_DATADOG_API_KEY"
printf '%s' "$DD_API_KEY" | kubectl -n datadog create secret generic datadog-secret \
  --from-file=api-key=/dev/stdin \
  --dry-run=client -o yaml | kubectl apply -f -

# OpenObserve auth Secret (referenced by Fluent Bit DaemonSet)
kubectl -n monitoring create secret generic openobserve-auth \
  --from-literal=ZO_ROOT_USER_EMAIL='admin@example.com' \
  --from-literal=ZO_ROOT_USER_PASSWORD='ChangeMe123!' \
  --dry-run=client -o yaml | kubectl apply -f -

# Sentry SaaS DSN (inject into app workloads)
kubectl create secret generic sentry-saas \
  --from-literal=dsn="https://<public_key>@o<org>.ingest.sentry.io/<project_id>" \
  --dry-run=client -o yaml | kubectl apply -f -

```

### 3. Install Datadog (Operator + `DatadogAgent` v2alpha1)

Clear any leftover `datadoghq.com` CRDs first if migrating from an older Helm release, then install the operator and apply the corrected `DatadogAgent` CR:

```bash
helm repo add datadog https://helm.datadoghq.com
helm repo update

kubectl get crd -o name | grep 'datadoghq\.com' | xargs -r kubectl delete 2>/dev/null || true

helm upgrade --install datadog-operator datadog/datadog-operator \
  -n datadog \
  --wait --timeout=300s

```

Save as `datadog-agent.yaml`:

```yaml
apiVersion: datadoghq.com/v2alpha1
kind: DatadogAgent
metadata:
  name: datadog
  namespace: datadog
spec:
  global:
    clusterName: kind-kenzup-local-2
    site: datadoghq.eu
    credentials:
      apiSecret:
        secretName: datadog-secret
        keyName: api-key
    tags:
      - "env:dev"
      - "project:kenzup"
  override:
    nodeAgent:
      env:
        - name: DD_HOSTNAME
          valueFrom:
            fieldRef:
              fieldPath: spec.nodeName
  features:
    clusterChecks:
      enabled: true
    orchestratorExplorer:
      enabled: false
    logCollection:
      enabled: true
      containerCollectAll: true
    apm:
      instrumentation:
        enabled: true
        targets:
          - name: default-target
            ddTraceVersions:
              python: "4"

```

```bash
kubectl apply -f datadog-agent.yaml

```

### 4. Install OpenObserve Standalone

```bash
helm repo add openobserve https://charts.openobserve.ai
helm repo update

helm upgrade --install openobserve openobserve/openobserve-standalone \
  -n openobserve \
  --set-string auth.ZO_ROOT_USER_EMAIL='admin@example.com' \
  --set-string auth.ZO_ROOT_USER_PASSWORD='ChangeMe123!' \
  --wait --timeout=600s

```

### 5. Install Fluent Bit (Fixed RBAC, ConfigMap, `parsers.conf`, and `DaemonSet`)

Save as `fluent-bit-kenzup.yaml`:

```yaml
apiVersion: v1
kind: ServiceAccount
metadata:
  name: fluent-bit
  namespace: monitoring
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: fluent-bit-kenzup
rules:
  - apiGroups: [""]
    resources: ["pods", "namespaces"]
    verbs: ["get", "list", "watch"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata:
  name: fluent-bit-kenzup
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: ClusterRole
  name: fluent-bit-kenzup
subjects:
  - kind: ServiceAccount
    name: fluent-bit
    namespace: monitoring
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: fluent-bit-config
  namespace: monitoring
data:
  fluent-bit.conf: |
    [SERVICE]
        Flush         5
        Daemon        Off
        Log_Level     info
        Parsers_File  /fluent-bit/etc/parsers.conf

    [INPUT]
        Name              tail
        Path              /var/log/containers/*.log
        multiline.parser  cri
        Tag               kube.*
        Mem_Buf_Limit     5MB
        Skip_Long_Lines   On

    [FILTER]
        Name                kubernetes
        Match               kube.*
        Kube_URL            https://kubernetes.default.svc:443
        Kube_CA_File        /var/run/secrets/kubernetes.io/serviceaccount/ca.crt
        Kube_Token_File     /var/run/secrets/kubernetes.io/serviceaccount/token
        Merge_Log           On
        Keep_Log            Off
        K8S-Logging.Parser  On
        K8S-Logging.Exclude On

    [OUTPUT]
        Name               http
        Match              kube.*
        Host               openobserve-openobserve-standalone.openobserve.svc.cluster.local
        Port               5080
        URI                /api/default/kenzup_logs/_json
        Format             json
        Json_date_key      _timestamp
        Json_date_format   iso8601
        tls                Off
        compress           gzip
        http_User          admin@example.com
        http_Passwd        ChangeMe123!

  parsers.conf: |
    [PARSER]
        Name        cri
        Format      regex
        Regex       ^(?<time>[^ ]+) (?<stream>stdout|stderr) (?<logtag>[^ ]*) (?<message>.*)$
        Time_Key    time
        Time_Format %Y-%m-%dT%H:%M:%S.%L%z
---
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: fluent-bit
  namespace: monitoring
  labels:
    app: fluent-bit
spec:
  selector:
    matchLabels:
      app: fluent-bit
  template:
    metadata:
      labels:
        app: fluent-bit
    spec:
      serviceAccountName: fluent-bit
      containers:
        - name: fluent-bit
          image: fluent/fluent-bit:latest
          env:
            - name: OO_USER
              valueFrom:
                secretKeyRef:
                  name: openobserve-auth
                  key: ZO_ROOT_USER_EMAIL
                  optional: true
            - name: OO_PASS
              valueFrom:
                secretKeyRef:
                  name: openobserve-auth
                  key: ZO_ROOT_USER_PASSWORD
                  optional: true
          volumeMounts:
            - name: config
              mountPath: /fluent-bit/etc/fluent-bit.conf
              subPath: fluent-bit.conf
            - name: config
              mountPath: /fluent-bit/etc/parsers.conf
              subPath: parsers.conf
            - name: varlogcontainers
              mountPath: /var/log/containers
              readOnly: true
            - name: varlogpods
              mountPath: /var/log/pods
              readOnly: true
            - name: dockercfg
              mountPath: /var/lib/docker/containers
              readOnly: true
          resources:
            requests:
              cpu: 50m
              memory: 64Mi
            limits:
              cpu: 300m
              memory: 256Mi
      volumes:
        - name: config
          configMap:
            name: fluent-bit-config
        - name: varlogcontainers
          hostPath:
            path: /var/log/containers
        - name: varlogpods
          hostPath:
            path: /var/log/pods
        - name: dockercfg
          hostPath:
            path: /var/lib/docker/containers

```

```bash
kubectl apply -f fluent-bit-kenzup.yaml
kubectl -n monitoring rollout status ds/fluent-bit --timeout=180s

```

*(If you want to restrict log collection strictly to `kenzup` namespace pods once they are running, change `Path /var/log/containers/*.log` to `Path /var/log/containers/*_kenzup_*.log`.)*

### 6. Install Grafana

```bash
helm repo add grafana https://grafana.github.io/helm-charts
helm repo update

cat <<'EOF' > grafana-values.yaml
persistence:
  enabled: true
  type: pvc
EOF

helm upgrade --install grafana grafana/grafana \
  -n monitoring \
  -f grafana-values.yaml \
  --wait --timeout=300s

```

### 7. Verify & Access UIs

```bash
kubectl get pods -n datadog -n monitoring -n openobserve -o wide
kubectl -n monitoring logs ds/fluent-bit --tail=30

# Grafana -> http://localhost:3000
kubectl -n monitoring get secret grafana -o jsonpath="{.data.admin-password}" | base64 -d; echo
kubectl -n monitoring port-forward svc/grafana 3000:80

# OpenObserve -> http://localhost:5080
kubectl -n openobserve port-forward svc/openobserve-openobserve-standalone 5080:5080

```