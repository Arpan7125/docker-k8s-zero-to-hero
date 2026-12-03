#!/usr/bin/env bash
# up.sh [--basic|--pipeline]: get ready to build infrastructure with Terraform. Safe to run again.
#
#   up.sh --basic      ONLY what you cannot write yourself: the terraform program + a place for its state (~1 min). Stages 1 to 6.
#   up.sh              also a light platform (image registry + the app image) and the runner's permissions        (~3 min). Stage 7 on.
#   up.sh --pipeline   also the full CI/CD platform (Jenkins + Git server) and YOUR infra repository with its Jenkins job
set -euo pipefail
. "$(dirname "$0")/lib.sh"
PIPELINE=0; BASIC=0
for a in "$@"; do case "$a" in --pipeline) PIPELINE=1 ;; --basic) BASIC=1 ;; *) die "unknown option: $a (use --basic or --pipeline)" ;; esac; done
need_cluster
cluster_healthy
need_memory 800 "Infra Factory" tfstate

ORIG_PATH="$PATH"
say "1/5 Terraform on this machine"
if ! command -v terraform >/dev/null 2>&1; then
  "$REPO/scripts/install-terraform.sh"
  export PATH="$HOME/.local/bin:$PATH"
  # This script's PATH dies with it. Make `terraform` work in YOUR terminal too: link it into a folder that is already on PATH.
  for d in /usr/local/bin "$HOME/bin"; do
    if [ -d "$d" ] && [ -w "$d" ] && case ":$ORIG_PATH:" in *":$d:"*) true ;; *) false ;; esac; then
      ln -sf "$HOME/.local/bin/terraform" "$d/terraform" && ok "linked terraform into $d (it works in every terminal now)" && break
    fi
  done
  command -v terraform >/dev/null 2>&1 || die "terraform was installed in ~/.local/bin but is not on your PATH. Run:  export PATH=\"\$HOME/.local/bin:\$PATH\"   then run this again"
else ok "$(terraform version | head -1)"; fi
case ":$ORIG_PATH:" in *":$HOME/.local/bin:"*) ;; *) command -v terraform >/dev/null 2>&1 && [ ! -x /usr/local/bin/terraform ] && warn "in your own terminal, run this ONCE so the terraform command is found:  export PATH=\"\$HOME/.local/bin:\$PATH\"" ;; esac

if [ "$BASIC" = 0 ]; then
say "2/5 The platform (image registry, mail catcher$([ "$PIPELINE" = 1 ] && echo ', Jenkins, Git server'))"
need_helm
if [ "$PIPELINE" = 1 ]; then
  kubectl -n cicd get sts jenkins >/dev/null 2>&1 && ok "full platform already installed" || "$COURSE_ROOT/cicd-observability/scripts/k8s-up.sh"
else
  kubectl -n cicd get deploy registry >/dev/null 2>&1 && ok "registry already there" || Z2H_QUIET_NEXT=1 "$COURSE_ROOT/cicd-observability/scripts/k8s-up.sh" --lite
fi

say "3/5 The IPL Match Day image (built inside the cluster the first time)"
"$COURSE_ROOT/cloud-native-ops/scripts/ensure-match-image.sh"

fi   # (end of the full platform: --basic skips it)

say "3b/5 Is this cluster's quota controller awake? (Terraform's namespaces carry a ResourceQuota: if the controller never fills it in, the cluster refuses to create Pods there)"
kubectl create ns z2h-quota-probe >/dev/null 2>&1 || true
kubectl -n z2h-quota-probe apply -f - >/dev/null 2>&1 <<'YAML'
apiVersion: v1
kind: ResourceQuota
metadata: { name: probe }
spec: { hard: { pods: "3" } }
YAML
qok=0
for _ in $(seq 1 24); do
  [ "$(kubectl -n z2h-quota-probe get resourcequota probe -o jsonpath='{.status.hard.pods}' 2>/dev/null)" = 3 ] && { qok=1; break; }
  sleep 5
done
kubectl delete ns z2h-quota-probe --wait=false >/dev/null 2>&1 || true
if [ "$qok" = 1 ]; then ok "the quota controller answered"; else
  printf '\033[1;31m✖ the cluster did not compute a ResourceQuota within 2 minutes.\033[0m Pods in a namespace with a quota would be refused ("status unknown for quota").\n'
  echo "  Look: kubectl -n kube-system get pods | grep controller-manager ; kubectl -n kube-system logs -l component=kube-controller-manager --tail=20"
  echo "  A cluster that is out of CPU or memory makes the controller slow: kubectl top nodes ; kubectl get pods -A | grep -vE 'Running|Completed'"
  die "fix the cluster first, then run this again"
fi

if [ "$BASIC" = 1 ]; then
  say "4/5 The state store (namespace tfstate)"
  out=$(kubectl apply -f "$HERE/platform/state-store.yaml" 2>&1) || die "kubectl apply failed: $out"
else
  say "4/5 The state store (namespace tfstate) and the pipeline runner's permissions"
  out=$(kubectl apply -f "$HERE/platform/00-tfstate-and-runner.yaml" 2>&1) || die "kubectl apply failed: $out"
fi

if [ "$PIPELINE" = 1 ]; then
  say "5/5 Your infra repository and its Jenkins job"
  [ -e "$HOME/infra" ] && warn "$HOME/infra already exists: skipping (delete it to create a fresh one)" || "$HERE/scripts/new-infra-repo.sh"
else
  say "5/5 Checking"
fi
if [ "$BASIC" = 1 ]; then
  command -v terraform >/dev/null 2>&1 && kubectl get ns tfstate >/dev/null 2>&1 && ok "ready: terraform is installed and the state store exists" || die "something is not ready: terraform or the tfstate namespace is missing"
else
  "$HERE/scripts/verify.sh" --platform || die "something is not ready: read the ✖ lines above"
fi

if [ "$BASIC" = 1 ]; then
  cat <<MSG

  You are ready for Stage 1: open the README and write your first Terraform file.
      ./cloud-native-ops/projects/infra-factory/README.md
  Check your work any time:   ./cloud-native-ops/projects/infra-factory/scripts/check.sh 1
  Remove everything again:    ./cloud-native-ops/projects/infra-factory/scripts/cleanup.sh -y
MSG
  exit 0
fi
cat <<MSG

  Build your first environment, by hand (the README, Step 1, has the same lines):
      ./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev plan      # read it: Terraform tells you everything it WILL do
      ./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev apply     # do exactly that
      ./cloud-native-ops/projects/infra-factory/scripts/verify.sh dev                  # prove it
  Remove everything again:  ./cloud-native-ops/projects/infra-factory/scripts/cleanup.sh
MSG
