#!/usr/bin/env bash
# k8s-up.sh: install the CI/CD platform on the cluster your kubectl points at. Safe to run again.
#
#   ./cicd-observability/scripts/k8s-up.sh               everything
#   ./cicd-observability/scripts/k8s-up.sh --no-gateway  skip Envoy Gateway (you cannot do blue/green or canary without it)
#   ./cicd-observability/scripts/k8s-up.sh --lite        only what the other projects need: namespaces, registry, mail catcher
#                                                        (no Git server, no Jenkins, no Gateway: about 300 MB instead of 3 GB)
#
# Installs: namespaces (with Pod Security), RBAC, an image registry, a Git server (Gitea), a mail catcher, Jenkins (Helm),
# and the Gateway API controller + production Gateway.  Needs: kubectl, helm, ~3 GB free memory, internet for images.
set -euo pipefail
. "$(dirname "$0")/k8s-lib.sh"
CHART_VERSION="5.11.0"
WITH_GATEWAY=1; LITE=0
for a in "$@"; do
  case "$a" in
    --no-gateway) WITH_GATEWAY=0 ;;
    --lite)       LITE=1; WITH_GATEWAY=0 ;;
    *) die "unknown option: $a   (use --lite or --no-gateway)" ;;
  esac
done

need_cluster; need_helm
cluster_healthy
[ "$LITE" = 1 ] || need_memory 2000 "the Ship It platform" stall-prod
say "Cluster: $(kubectl config current-context)"
NO_SC=0
kubectl get storageclass 2>/dev/null | grep -q '(default)' || NO_SC=1

# Apply quietly: show nothing on success (the "cicd" namespace deliberately only WARNS about Pod Security "restricted",
# because Kaniko and the registry run as root), show everything on failure.
apply_quiet() {
  local out; out=$(kubectl apply "$@" 2>&1) || { echo "$out" >&2; die "kubectl apply failed: see above"; }
}

wait_ns_settled cicd stall-staging stall-prod       # a removal from a moment ago may still be finishing
say "Namespaces (with Pod Security) and permissions"
apply_quiet -f "$K8S_DIR/platform/00-namespaces.yaml" -f "$K8S_DIR/platform/rbac.yaml"

say "Publishing the pipeline scripts (ConfigMap z2h-pipeline: every build Pod mounts them at /opt/z2h)"
kubectl -n cicd create configmap z2h-pipeline --from-file="$K8S_DIR/pipeline" --dry-run=client -o yaml | kubectl apply -f - >/dev/null \
  || die "could not publish the pipeline scripts"

say "Mail catcher, image registry and Git server"
apply_quiet -f "$COURSE_ROOT/kubernetes/20-projects/mailpit.yaml"
SERVICES="registry"
apply_quiet -f "$K8S_DIR/platform/registry.yaml"
if [ "$LITE" = 0 ]; then apply_quiet -f "$K8S_DIR/platform/gitea.yaml"; SERVICES="registry gitea"; fi
if [ "$NO_SC" = 1 ]; then
  warn "this cluster has no default StorageClass, so PersistentVolumeClaims would stay Pending (Scenario S4.3)."
  warn "Using plain Pod storage (emptyDir) for the registry and the Git server instead. Fine for a lab: if those Pods restart,"
  warn "built images and pushed repos are lost (re-run the pipeline / new-app-repo.sh). To get real volumes, install a StorageClass, then run this again."
  for d in $SERVICES; do
    kubectl -n cicd patch deploy "$d" --type=json \
      -p '[{"op":"replace","path":"/spec/template/spec/volumes/0","value":{"name":"data","emptyDir":{}}}]' >/dev/null
  done
  kubectl -n cicd delete pvc registry-data gitea-data --ignore-not-found --wait=false >/dev/null
fi
kubectl -n cicd rollout status deploy/registry --timeout=5m >/dev/null || die "the registry did not start. Look: kubectl -n cicd get pods,pvc ; kubectl -n cicd describe pod -l app=registry   (a Pending PVC means no StorageClass: Scenario S4.3)"
kubectl -n mail rollout status deploy/mailpit --timeout=3m >/dev/null || warn "mailpit is not ready yet"
if [ "$LITE" = 1 ]; then
  ok "Lite platform is up: namespaces, registry, mail catcher."
  [ -n "${Z2H_QUIET_NEXT:-}" ] || echo "   Next: ./cicd-observability/scripts/ensure-image.sh   (builds the Chai Stall image into the registry, once)"   # other projects that only need the registry set Z2H_QUIET_NEXT=1
  exit 0
fi
kubectl -n cicd create secret generic jenkins-lab-secrets \
  --from-literal=deploy-token="s3cr3t-deploy-token-42" --from-literal=gitea-password="$GITEA_PASSWORD" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n cicd rollout status deploy/gitea --timeout=5m >/dev/null || die "Gitea did not start. Look: kubectl -n cicd logs deploy/gitea"

say "Creating the Git server's login ($GITEA_USER)"
out=$(kubectl -n cicd exec deploy/gitea -- gitea admin user create --username "$GITEA_USER" --password "$GITEA_PASSWORD" \
  --email "z2h@stall.local" --admin --must-change-password=false 2>&1 || true)
echo "$out" | grep -qE "successfully created|already exists" || warn "unexpected answer from Gitea: $out"

HELM_LOG=$(mktemp); trap 'rm -f "$HELM_LOG"' EXIT      # helm's harmless "watch ended" lines stay out of your terminal unless the install fails
say "Installing Jenkins ${CHART_VERSION} (3 to 5 minutes the first time: it downloads plugins)"
# Fetch the chart straight from its URL (--repo): no saved repo list to be missing or stale.
_i=0; until curl -fsS -m 30 -o /dev/null https://charts.jenkins.io/index.yaml 2>"$HELM_LOG"; do
  _i=$((_i+1)); [ "$_i" -lt 3 ] || die "cannot reach https://charts.jenkins.io (the Jenkins chart). This lab blocks it or has no internet: $(tail -1 "$HELM_LOG"). Try again in a minute, or use another lab/cluster."
  sleep 3
done
JENKINS_SIZES=()
if small_lab; then
  warn "SMALL LAB: using the small demo sizes for Jenkins (Java heap capped at 512 MB). Real Jenkins controllers get 2 GB+ and their own node. Force the normal sizes: SMALL_LAB=0"
  JENKINS_SIZES=(-f "$K8S_DIR/platform/jenkins-values-small.yaml")
fi
helm upgrade --install jenkins jenkins --repo https://charts.jenkins.io --version "$CHART_VERSION" -n cicd \
  -f "$K8S_DIR/platform/jenkins-values.yaml" ${JENKINS_SIZES[@]+"${JENKINS_SIZES[@]}"} --wait --timeout 10m >/dev/null 2>"$HELM_LOG" &
HELM_PID=$!
progress_while "$HELM_PID" cicd "Jenkins"
wait "$HELM_PID" \
  || { grep -v 'reflector.go' "$HELM_LOG" | tail -15 >&2; die "Jenkins did not finish installing. Look: kubectl -n cicd get pods ; kubectl -n cicd logs jenkins-0 -c jenkins | tail -30"; }

if [ "$WITH_GATEWAY" = 1 ]; then
  say "Gateway API controller (Envoy Gateway) and production's Gateway + HTTPRoute"
  "$COURSE_ROOT/scripts/install-gateway.sh"
  apply_quiet -f "$K8S_DIR/platform/prod-gateway.yaml"
  # The signboard (weights) belongs to the pipeline: create it only the first time, or a re-run would send customers back to blue.
  kubectl -n stall-prod get httproute chai >/dev/null 2>&1 || apply_quiet -f "$K8S_DIR/platform/prod-route.yaml"
fi

ok "Platform is up."
cat <<MSG

  Open the doors (one command, leaves port-forwards running in the background):
      ./cicd-observability/scripts/forward.sh start
  Then create YOUR copy of the app and push it to the in-cluster Git server:
      ./cicd-observability/scripts/new-app-repo.sh
  Check everything:   kubectl get pods -A | grep -vE 'Running|Completed'     (nothing should be listed)
MSG
