#!/usr/bin/env bash
# journey-test.sh: run the whole hands-on journey (stages 1 to 8 and 10) with REAL Terraform against the cluster kubectl points at,
# exactly as the README tells a learner, using the tested files in solutions/. Also runs check.sh after every stage and cleanup.sh at the end.
#
#   ./cloud-native-ops/projects/infra-factory/tests/journey-test.sh            needs: a cluster, kubectl, terraform (up.sh --basic installs it)
#   JOURNEY_SKIP_APP=1 ...                                                     skip stages 7 and 8 (they need the image registry and Docker)
# CI runs this on a throwaway kind cluster. It creates and destroys namespaces chai-* and tfstate: use a disposable cluster.
set -uo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
COURSE="$(cd "$HERE/../../.." && pwd)"
SOL="$HERE/solutions"
export PATH="$HOME/.local/bin:$PATH"
WORK=$(mktemp -d); export CHAI_INFRA="$WORK"
fails=0
pass() { printf '  \033[1;32m✔\033[0m %s\n' "$*"; }
miss() { printf '  \033[1;31m✖\033[0m %s\n' "$*"; fails=$((fails+1)); }
stage() { printf '\n\033[1;36m▶ %s\033[0m\n' "$*"; }
tf() { terraform -chdir="$WORK" "$@"; }
# expect "what" 'regex' cmd...   → run the command, it must succeed AND its output must match the regex
expect() { local what=$1 re=$2; shift 2; local out; out=$("$@" 2>&1); local rc=$?
  if [ $rc -eq 0 ] && printf '%s' "$out" | grep -Eq "$re"; then pass "$what"; else miss "$what (exit $rc; wanted /$re/)"; printf '%s\n' "$out" | tail -12 | sed 's/^/      /'; fi; }
# expect_fail "what" 'regex' cmd...  → the command must FAIL and print the regex
expect_fail() { local what=$1 re=$2; shift 2; local out; out=$("$@" 2>&1); local rc=$?
  if [ $rc -ne 0 ] && printf '%s' "$out" | grep -Eq "$re"; then pass "$what"; else miss "$what (exit $rc; wanted a failure matching /$re/)"; printf '%s\n' "$out" | tail -12 | sed 's/^/      /'; fi; }
ok_cmd() { local what=$1; shift; if "$@" >/dev/null 2>&1; then pass "$what"; else miss "$what"; fi; }
put() { cp -r "$SOL/$1/." "$WORK/"; }                      # "write the stage's files"
apply() { tf apply -auto-approve -input=false -no-color 2>&1 | tail -3; return "${PIPESTATUS[0]}"; }
check() { "$HERE/scripts/check.sh" "$1" >/tmp/journey-check.out 2>&1 && pass "check.sh $1 agrees" || { miss "check.sh $1 found problems"; sed 's/^/      /' /tmp/journey-check.out | tail -15; }; }

command -v terraform >/dev/null || { echo "terraform is not installed: ./cloud-native-ops/projects/infra-factory/scripts/up.sh --basic"; exit 1; }
kubectl get ns tfstate >/dev/null 2>&1 || { echo "the state store is missing: ./cloud-native-ops/projects/infra-factory/scripts/up.sh --basic"; exit 1; }

stage "Stage 1: first resource"
put stage-1; ok_cmd "terraform init" tf init -input=false -no-color
ok_cmd "terraform fmt -check" tf fmt -check -no-color
ok_cmd "terraform validate" tf validate -no-color
expect "plan: 1 to add" 'Plan: 1 to add, 0 to change, 0 to destroy' tf plan -input=false -no-color
expect "apply creates it" 'Apply complete! Resources: 1 added' tf apply -auto-approve -input=false -no-color
expect "second plan: no changes (idempotent)" 'No changes' tf plan -input=false -no-color
ok_cmd "kubectl sees the namespace and its owner label" bash -c "kubectl get ns chai-dev -o jsonpath='{.metadata.labels.z2h/owner}' | grep -q chai-platform-team"
ok_cmd "state file exists locally" test -s "$WORK/terraform.tfstate"
check 1

stage "Stage 2: variables, outputs, forces replacement"
put stage-2
expect "plan only adds the output" 'Changes to Outputs' tf plan -input=false -no-color
expect "apply stores the output" 'Apply complete' tf apply -auto-approve -input=false -no-color
expect "terraform output" 'chai-dev' tf output namespace
expect "a different env FORCES REPLACEMENT" 'forces replacement' tf plan -input=false -no-color -var env=staging
check 2

stage "Stage 3: landing zone and drift"
put stage-3
expect "plan: 3 to add" 'Plan: 3 to add, 0 to change, 0 to destroy' tf plan -input=false -no-color
expect "apply" 'Apply complete! Resources: 3 added' tf apply -auto-approve -input=false -no-color
ok_cmd "quota pods = 6" bash -c "[ \"\$(kubectl -n chai-dev get resourcequota environment-budget -o jsonpath='{.spec.hard.pods}')\" = 6 ]"
expect "state list shows the quota" 'kubernetes_resource_quota_v1.budget' tf state list
kubectl -n chai-dev patch resourcequota environment-budget --type=merge -p '{"spec":{"hard":{"pods":"60"}}}' >/dev/null
expect "the hand-edit is DETECTED (drift)" 'Plan: 0 to add, 1 to change, 0 to destroy' tf plan -input=false -no-color
expect "apply puts it back" 'Apply complete! Resources: 0 added, 1 changed' tf apply -auto-approve -input=false -no-color
ok_cmd "quota pods = 6 again" bash -c "[ \"\$(kubectl -n chai-dev get resourcequota environment-budget -o jsonpath='{.spec.hard.pods}')\" = 6 ]"
check 3

stage "Stage 4: remote state and the lock"
put stage-4
expect "migrate state to the cluster" 'Successfully configured the backend' tf init -migrate-state -force-copy -input=false -no-color
ok_cmd "the state Secret exists" kubectl -n tfstate get secret tfstate-default-chai
rm -f "$WORK/terraform.tfstate" "$WORK/terraform.tfstate.backup"
expect "plan after the move: no changes (nothing lost)" 'No changes' tf plan -input=false -no-color
# the lock: an apply that waits at its confirmation prompt holds the lock (stdin stays open for 25 s)
( sleep 25 ) | terraform -chdir="$WORK" apply -var pod_limit=8 -no-color >"$WORK/apply-waiting.out" 2>&1 &
sleep 10
expect_fail "a second writer is REFUSED by the lock" 'Error acquiring the state lock' tf plan -input=false -no-color
wait
expect "after the first run ends the lock is released" 'No changes' tf plan -input=false -no-color
check 4

stage "Stage 5: module, moved, three environments"
put stage-5; rm -f "$WORK/terraform.tfvars"
ok_cmd "terraform init (modules)" tf init -input=false -no-color
ok_cmd "terraform validate" tf validate -no-color
expect "dev is MOVED, not rebuilt" 'Plan: 0 to add, 0 to change, 0 to destroy' tf plan -input=false -no-color
mv "$WORK/moved.tf" "$WORK/moved.tf.off"
expect "WITHOUT moved.tf Terraform would destroy and rebuild dev" 'Plan: 4 to add, 0 to change, 4 to destroy' tf plan -input=false -no-color
mv "$WORK/moved.tf.off" "$WORK/moved.tf"
cp "$SOL/stage-5/terraform.tfvars" "$WORK/"
expect "tfvars: 8 to add (staging + prod)" 'Plan: 8 to add, 0 to change, 0 to destroy' tf plan -input=false -no-color
expect "apply" 'Apply complete! Resources: 8 added' tf apply -auto-approve -input=false -no-color
ok_cmd "three environments exist" kubectl get ns chai-dev chai-staging chai-prod
ok_cmd "prod's quota is 20" bash -c "[ \"\$(kubectl -n chai-prod get resourcequota environment-budget -o jsonpath='{.spec.hard.pods}')\" = 20 ]"
check 5

stage "Stage 6: import"
kubectl create namespace chai-legacy >/dev/null 2>&1
cat > "$WORK/legacy.tf" <<'EOT'
resource "kubernetes_namespace_v1" "legacy" {
  metadata {
    name = "chai-legacy"
  }
}
EOT
expect_fail "the naive way fails: it already exists" 'already exists' tf apply -auto-approve -input=false -no-color
put stage-6
expect "plan: 1 to import" '1 to import' tf plan -input=false -no-color
expect "apply imports it" '1 imported' tf apply -auto-approve -input=false -no-color
ok_cmd "chai-legacy now has the owner label" bash -c "[ -n \"\$(kubectl get ns chai-legacy -o jsonpath='{.metadata.labels.z2h/owner}')\" ]"
check 6

if [ "${JOURNEY_SKIP_APP:-0}" = 1 ]; then
  stage "Stages 7 and 8 skipped (JOURNEY_SKIP_APP=1)"
else
  stage "Stage 7: the app with Helm"
  put stage-7; cp -r "$COURSE/cicd-observability/k8s/chart/chai-stall" "$WORK/chart"
  ok_cmd "terraform init (helm provider)" tf init -input=false -no-color
  ok_cmd "terraform validate" tf validate -no-color
  expect "plan: 3 releases" 'Plan: 3 to add, 0 to change, 0 to destroy' tf plan -input=false -no-color
  expect "apply (waits for Ready Pods)" 'Apply complete! Resources: 3 added' tf apply -auto-approve -input=false -no-color
  check 7
  sed -i 's/dev     = { pod_limit = 6, replicas = 1 }/dev     = { pod_limit = 6, replicas = 2 }/' "$WORK/terraform.tfvars"
  expect "changing replicas is a 1-line plan" 'Plan: 0 to add, 1 to change, 0 to destroy' tf plan -input=false -no-color
  expect "apply" 'Apply complete! Resources: 0 added, 1 changed' tf apply -auto-approve -input=false -no-color
  ok_cmd "dev now runs 2 Pods" bash -c "[ \"\$(kubectl -n chai-dev get deploy chai-stall -o jsonpath='{.status.readyReplicas}')\" = 2 ]"
  expect "a new image tag changes each environment's release (3 to change)" 'Plan: 0 to add, 3 to change, 0 to destroy' tf plan -input=false -no-color -var image_tag=1.5.1
  cp "$SOL/stage-7/terraform.tfvars" "$WORK/"; expect "back to 1 replica" 'Apply complete' tf apply -auto-approve -input=false -no-color

  stage "Stage 8: policy"
  put stage-8
  if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then check 8; else echo "  • no Docker: policy stage skipped"; fi
fi

stage "Stage 10: destroy"
expect "destroy" 'Destroy complete' tf destroy -auto-approve -input=false -no-color
ok_cmd "no chai namespace is left" bash -c "[ -z \"\$(kubectl get ns -o name | grep -E 'namespace/chai-(dev|staging|prod|legacy)')\" ]"
check 10

stage "cleanup.sh: removes the state store, and is safe to repeat"
expect "cleanup (1st run)" 'Clean|nothing' "$HERE/scripts/cleanup.sh" -y
expect "cleanup (2nd run)" 'Clean|nothing' "$HERE/scripts/cleanup.sh" -y
rm -rf "$WORK"
echo
if [ "$fails" -eq 0 ]; then printf '\033[1;32m✔ the whole hands-on journey works with real Terraform.\033[0m\n'; exit 0; fi
printf '\033[1;31m✖ %s check(s) failed.\033[0m\n' "$fails"; exit 1
