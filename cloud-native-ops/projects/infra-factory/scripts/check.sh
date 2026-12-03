#!/usr/bin/env bash
# check.sh N: did YOU do stage N of the hands-on journey right? One ✔ or ✖ per fact, and the command to look with when it is ✖.
# It reads your cluster and your Terraform folder. It changes nothing. (Your folder: ~/ipl-infra, or set IPL_INFRA=/other/path)
#   ./cloud-native-ops/projects/infra-factory/scripts/check.sh 3
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_cluster
export PATH="$HOME/.local/bin:$PATH"
# lib.sh sets HELM_DRIVER=configmap for the FINISHED reference repo. Your journey uses Helm's default (Secrets): a leaked HELM_DRIVER makes
# Terraform's Helm provider look in the wrong place and report a release that exists as "to be created".
unset HELM_DRIVER
STAGE=${1:-}
case "$STAGE" in [1-9]|10) ;; *) sed -n '2,5p' "$0"; die "usage: check.sh STAGE   (STAGE is 1 to 10)" ;; esac
DIR=${IPL_INFRA:-$HOME/ipl-infra}
fail=0
chk() { local label=$1 hint=$2; shift 2; if "$@" >/dev/null 2>&1; then printf '  \033[1;32m✔\033[0m %s\n' "$label"; else printf '  \033[1;31m✖\033[0m %s\n      → %s\n' "$label" "$hint"; fail=$((fail+1)); fi; }
tf() { terraform -chdir="$DIR" "$@"; }
# exit code 0 = "No changes": your code and the cluster AGREE. (2 = they differ, 1 = error)
no_changes() { tf plan -detailed-exitcode -input=false -lock=false -no-color; }
ns_label() { kubectl get ns "$1" -o jsonpath="{.metadata.labels.$2}" 2>/dev/null; }
echo "Stage $STAGE"
chk "terraform is installed" "./cloud-native-ops/projects/infra-factory/scripts/up.sh --basic" command -v terraform
chk "your folder $DIR has .tf files" "mkdir -p $DIR and write the files the README shows" bash -c "ls '$DIR'/*.tf"
chk "you ran terraform init (the folder has .terraform/)" "cd $DIR && terraform init" test -d "$DIR/.terraform"

case "$STAGE" in
  1)
    chk "namespace ipl-dev exists in the cluster" "terraform apply, then: kubectl get ns ipl-dev --show-labels" kubectl get ns ipl-dev
    chk "it carries the owner label" "kubectl get ns ipl-dev --show-labels" bash -c "[ -n \"\$(kubectl get ns ipl-dev -o jsonpath='{.metadata.labels.z2h/owner}')\" ]"
    chk "Terraform remembers it (a state file exists)" "terraform apply creates terraform.tfstate in $DIR" test -s "$DIR/terraform.tfstate"
    chk "no changes: the code and the cluster agree" "terraform plan shows what differs" no_changes ;;
  2)
    chk "you split the code into variables.tf, outputs.tf and versions.tf" "see the README, Stage 2" bash -c "ls '$DIR'/variables.tf '$DIR'/outputs.tf '$DIR'/versions.tf"
    chk "the output 'namespace' says ipl-dev" "terraform apply (an output is only stored after an apply), then terraform output namespace" bash -c "[ \"\$(terraform -chdir='$DIR' output -raw namespace)\" = ipl-dev ]"
    chk "no changes: the code and the cluster agree" "terraform plan shows what differs" no_changes ;;
  3)
    chk "a ResourceQuota limits the Pods (environment-budget)" "terraform apply; kubectl -n ipl-dev get resourcequota" kubectl -n ipl-dev get resourcequota environment-budget
    chk "container defaults exist (LimitRange)" "kubectl -n ipl-dev get limitrange" kubectl -n ipl-dev get limitrange container-defaults
    chk "default-deny NetworkPolicy exists" "kubectl -n ipl-dev get networkpolicy" kubectl -n ipl-dev get networkpolicy default-deny-ingress
    chk "no drift: the quota is what the code says (not the hand-edit)" "terraform plan shows the difference; terraform apply puts it back" no_changes ;;
  4)
    chk "your state is stored in the cluster (Secret tfstate-default-ipl)" "terraform init -migrate-state, then: kubectl -n tfstate get secret" kubectl -n tfstate get secret tfstate-default-ipl
    chk "no local state file is left behind (or it is empty)" "rm $DIR/terraform.tfstate $DIR/terraform.tfstate.backup  after the migration succeeded" bash -c "[ ! -s '$DIR/terraform.tfstate' ]"
    chk "no changes: the code and the cluster agree" "terraform plan shows what differs" no_changes ;;
  5)
    chk "the three environments exist: ipl-dev, ipl-staging, ipl-prod" "terraform apply (with terraform.tfvars listing all three)" kubectl get ns ipl-dev ipl-staging ipl-prod
    chk "the module is used once per environment" "terraform state list | grep module.environment" bash -c "terraform -chdir='$DIR' state list | grep -c 'module.environment\\[' | grep -qE '^1[2-9]|^[2-9][0-9]'"
    chk "prod's quota is bigger than dev's (the tfvars at work)" "kubectl -n ipl-prod get resourcequota -o yaml | grep pods" bash -c "[ \"\$(kubectl -n ipl-prod get resourcequota environment-budget -o jsonpath='{.spec.hard.pods}')\" = 20 ]"
    chk "no changes: dev was MOVED into the module, not rebuilt" "a plan that wants to destroy ipl-dev means a moved block is missing" no_changes ;;
  6)
    chk "ipl-legacy is now managed by Terraform" "terraform state list | grep legacy" bash -c "terraform -chdir='$DIR' state list | grep -q kubernetes_namespace_v1.legacy"
    chk "it now carries the owner label (it was created without)" "terraform apply adds the labels" bash -c "[ -n \"\$(kubectl get ns ipl-legacy -o jsonpath='{.metadata.labels.z2h/owner}')\" ]"
    chk "no changes: the code and the cluster agree" "terraform plan shows what differs" no_changes ;;
  7)
    chk "chart copied into your folder (chart/Chart.yaml)" "cp -r cloud-native-ops/chart/match-day $DIR/chart" test -s "$DIR/chart/Chart.yaml"
    chk "the app is released in ipl-dev (Helm release match-day)" "terraform apply; helm list -n ipl-dev" bash -c "helm status match-day -n ipl-dev | grep -q 'STATUS: deployed'"
    chk "dev runs 1 Pod (or 2 after the experiment), staging 2, prod 3 (the environments map at work)" "kubectl get deploy -A | grep match-day   (nothing there? you probably did not type yes at the apply prompt: run terraform apply again)" bash -c "d=\$(kubectl -n ipl-dev get deploy match-day -o jsonpath='{.status.readyReplicas}'); { [ \"\$d\" = 1 ] || [ \"\$d\" = 2 ]; } && [ \"\$(kubectl -n ipl-staging get deploy match-day -o jsonpath='{.status.readyReplicas}')\" = 2 ] && [ \"\$(kubectl -n ipl-prod get deploy match-day -o jsonpath='{.status.readyReplicas}')\" = 3 ]"
    chk "no changes: the code and the cluster agree" "terraform plan shows what differs. Plan says changes? run terraform apply and type yes (if you used -var image_tag=1.0.1, run plain terraform apply to go back to 1.0.0)" no_changes ;;
  8)
    chk "your policy file exists (policy/plan.rego)" "see the README, Stage 8" test -s "$DIR/policy/plan.rego"
    if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
      T=$(mktemp -d); chmod 755 "$T"; trap 'rm -rf "$T"' EXIT
      CT="docker run --rm --user $(id -u):$(id -g) -v $T:/w:ro -v $DIR/policy:/policy:ro -w /w openpolicyagent/conftest:v0.62.0"
      tf plan -input=false -lock=false -no-color -out="$T/good.tfplan" >/dev/null 2>&1; tf show -json "$T/good.tfplan" > "$T/good.json" 2>/dev/null; chmod 644 "$T"/*.json
      chk "the inspector APPROVES your normal plan" "run: terraform plan -out=tfplan, terraform show -json tfplan > plan.json, then conftest" $CT test --policy /policy good.json
      tf plan -input=false -lock=false -no-color -var image_tag=latest -out="$T/bad.tfplan" >/dev/null 2>&1; tf show -json "$T/bad.tfplan" > "$T/bad.json" 2>/dev/null; chmod 644 "$T"/*.json
      chk "the inspector REFUSES a plan with image tag 'latest'" "rule 2 of policy/plan.rego should fail on image.tag = latest" bash -c "! $CT test --policy /policy bad.json"
    else echo "  • Docker is not available: skipped running the policy check (the README shows how to run it)"; fi ;;
  9)
    echo "  • Stage 9 is the pipeline. Check it with:  ./cloud-native-ops/projects/infra-factory/scripts/verify.sh   (it checks the pipeline's environments)"
    chk "the full platform (Jenkins) is installed" "./cloud-native-ops/projects/infra-factory/scripts/up.sh --pipeline" kubectl -n cicd get sts jenkins ;;
  10)
    chk "no ipl-* namespace is left" "terraform destroy in $DIR (README Stage 10)" bash -c "[ -z \"\$(kubectl get ns -o name | grep -E 'namespace/ipl-(dev|staging|prod|legacy)')\" ]"
    chk "your Terraform state is empty" "terraform state list should print nothing" bash -c "[ -z \"\$(terraform -chdir='$DIR' state list 2>/dev/null)\" ]" ;;
esac
echo
if [ "$fail" -eq 0 ]; then ok "Stage $STAGE is done. Well done."; exit 0; fi
printf '\033[1;31m%d check(s) need attention: read the → lines.\033[0m\n' "$fail"; exit 1
