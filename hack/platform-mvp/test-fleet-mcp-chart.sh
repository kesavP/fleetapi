#!/usr/bin/env bash
# Checks the hub chart's fleet-mcp template: nothing renders unless enabled; the pod is locked down (non-root, read-only root, no
# token); the hub defaults to the telemetry-ingest Service and can be overridden; the Ingress publishes /mcp only, and only with
# TLS; and no Secret or key is rendered (the server holds none). Rendering only (needs Docker and network).
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
chart="$root/deploy/platform-mvp/chart"
helm_image="${HELM_IMAGE:-alpine/helm:3.16.4}"

fail() { echo "FAIL: $1" >&2; exit 1; }
render() { docker run --rm -v "$chart":/chart:ro "$helm_image" template h /chart/hub-services -s templates/fleet-mcp.yaml "$@"; }
docs() { render --set fleetMcp.enabled=true "$@" | python3 -c '
import sys, yaml, json
print(json.dumps([d for d in yaml.safe_load_all(sys.stdin) if d]))'; }
check() { python3 -c "
import sys, json
docs = {d['kind']: d for d in json.load(sys.stdin)}
dep, svc = docs['Deployment'], docs['Service']
ing = docs.get('Ingress')
c = dep['spec']['template']['spec']['containers'][0]
$1" ; }
ingress=(--set fleetMcp.ingress.enabled=true --set fleetMcp.ingress.host=mcp.example.com)

echo "== disabled by default: nothing renders"
out="$(render 2>&1 || true)"
grep -q "could not find template" <<<"$out" || fail "rendered while disabled: $out"

echo "== defaults: ClusterIP, no Ingress, locked-down pod, hub is telemetry-ingest"
docs | check '
assert svc["spec"]["type"] == "ClusterIP", svc["spec"]
assert ing is None, "an Ingress by default"
sc = c["securityContext"]
assert sc["readOnlyRootFilesystem"] is True and sc["runAsNonRoot"] is True and sc["allowPrivilegeEscalation"] is False
assert sc["capabilities"]["drop"] == ["ALL"] and sc["runAsUser"] == 65532
assert dep["spec"]["template"]["spec"]["automountServiceAccountToken"] is False
assert c["args"] == ["http", "--listen=:8090", "--hub=http://telemetry-ingest.monitoring.svc.cluster.local"], c["args"]
assert "env" not in c, "no key, no environment"
assert c["readinessProbe"]["httpGet"]["path"] == "/healthz"
' || fail "defaults"

echo "== no Secret or key is rendered"
render --set fleetMcp.enabled=true "${ingress[@]}" --set fleetMcp.ingress.tlsSecretName=mcp-tls | grep -qE '^kind: Secret' && fail "a Secret was rendered"

echo "== hub, default project and namespaces are honoured"
docs --set fleetMcp.hub=http://api.example:9000 --set fleetMcp.defaultProject=shop | check '
assert c["args"][2:] == ["--hub=http://api.example:9000", "--project=shop"], c["args"]' || fail "hub"
docs --set telemetryIngest.namespace=obs --set fleetMcp.namespace=ai | check '
assert dep["metadata"]["namespace"] == "ai"
assert c["args"][2] == "--hub=http://telemetry-ingest.obs.svc.cluster.local"' || fail "namespaces"

echo "== the Ingress needs a host and a TLS secret, and publishes /mcp only"
out="$(render --set fleetMcp.enabled=true --set fleetMcp.ingress.enabled=true 2>&1 || true)"
grep -q "fleetMcp.ingress.host is needed" <<<"$out" || fail "an Ingress without a host: $out"
out="$(render --set fleetMcp.enabled=true "${ingress[@]}" 2>&1 || true)"
grep -q "tlsSecretName is needed" <<<"$out" || fail "an Ingress without TLS: $out"
docs "${ingress[@]}" --set fleetMcp.ingress.tlsSecretName=mcp-tls --set fleetMcp.ingress.className=nginx \
     --set 'fleetMcp.ingress.annotations.cert-manager\.io/cluster-issuer=letsencrypt' | check '
spec = ing["spec"]
assert spec["ingressClassName"] == "nginx"
assert spec["tls"] == [{"hosts": ["mcp.example.com"], "secretName": "mcp-tls"}], spec["tls"]
paths = spec["rules"][0]["http"]["paths"]
assert [(p["path"], p["pathType"]) for p in paths] == [("/mcp", "Exact")], paths
assert ing["metadata"]["annotations"]["cert-manager.io/cluster-issuer"] == "letsencrypt"' || fail "Ingress"

echo "PASS: fleet-mcp chart"
