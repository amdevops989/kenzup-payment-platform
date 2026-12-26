# 1. Clean up Alloy / Loki / failed Filebeat
helm -n monitoring uninstall alloy loki 2>/dev/null || true
kubectl -n monitoring delete ds filebeat configmap/filebeat-config \
  clusterrolebinding/filebeat-kenzup clusterrole/filebeat-kenzup serviceaccount/filebeat \
  --ignore-not-found

# 2. Apply OpenObserve + Fluent Bit manifests
kubectl apply -f k8s/openobserve-monitoring.yaml
kubectl apply -f k8s/fluent-bit-openobserve.yaml

# 3. Rollout & verify monitoring
kubectl -n monitoring rollout status deployment/openobserve --timeout=180s
kubectl -n monitoring rollout status daemonset/fluent-bit --timeout=180s
kubectl -n monitoring logs ds/fluent-bit --tail=30

# 4. Wire Sentry secret into kenzup workloads & confirm KEDA
kubectl -n kenzup get secret kenzup-sentry >/dev/null 2>&1 && \
  kubectl -n kenzup set env deploy/api deploy/worker --from=secret/kenzup-sentry || true
kubectl -n kenzup get scaledobject/kenzup-worker-scaler hpa/keda-hpa-kenzup-worker-scaler
