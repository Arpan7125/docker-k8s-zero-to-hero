> 📦 **This is the *finished* reference repository** (`infra-repo/`) that the pipeline in Stage 9 of the [hands-on journey](../README.md) deploys, and that Production Ready builds on. It is here to **read and compare against what you wrote yourself**; you do not need it to learn Terraform. In it, `scripts/tf.sh` is a thin wrapper around exactly the commands you type in the journey (so a person and a pipeline run identical steps).

# 🏁 Infra Factory: build whole environments with Terraform, ship them with a pipeline

> ⏱ about 2.5 hours (the ⭐ steps are a 50-minute live path) · 🟡→🔴 · Needs: any cluster from the Kubernetes labs, `kubectl`, `helm`, `python3`, `curl`, and (for Step 6) 3 GB free memory
> **The goal:** create `dev`, `staging` and `prod` **from code**, see exactly what will change *before* it changes, let a robot refuse dangerous plans, catch someone who edits the cluster by hand, and run all of it from a **pipeline with an approval button**.

> 🧭 **Before you begin (30 seconds, same for every project)**
> 1. Open a terminal **in the course folder** (the one that contains `cicd-observability/` and `cloud-native-ops/`). Check with `ls`. Every command below is written to run from there, so you never need `cd`.
> 2. `kubectl get nodes` must show every node **Ready**. If it errors, fix your cluster first (kind, minikube, Docker Desktop, Killercoda or iximuz all work).
> 3. Run **one project at a time**. Finished? Run its `cleanup.sh` before starting another.
> 4. Every step ends with a ✔ or ✖ line. If you see a ✖, read the `→` hint under it. Still stuck? Copy that line and what is printed after it, and ask.
> 5. In a browser lab (Killercoda, iximuz) pages like Grafana open through the lab's **port / Traffic** panel, not `localhost`; each step says which port.
> 6. 📝 **This is a demo, not production.** On a small lab (under about 2.6 GB free) the scripts print a *DEMO MODE* / *SMALL LAB* notice and switch to **smaller demo sizes** by themselves (for example Jenkins with a 512 MB Java heap, Prometheus keeping 2 hours of data); force the normal sizes with `SMALL_LAB=0`. A real cluster would give each of these tools more room (for example Jenkins about 2 GB, Prometheus several GB) and would run them on separate nodes. If a Pod stays Pending or keeps restarting, memory is the reason: free some or use a bigger cluster.
> 7. 💻 **Best way to learn: your own computer.** [Run every project on a local kind cluster](../../../../cicd-observability/local-cluster/README.md) that stays up until you stop it (`local-cluster.sh check` tells you if your machine is ready).

## 🧠 The idea, in one cricket league
You run the servers for one **IPL Match Day** app. It works. Now you want **three** copies: a practice one (dev), a rehearsal one (staging), the real one (prod).

- **ClickOps** = you walk to each stadium and tell the groundsmen what to build. Each ground comes out a little different. Nobody remembers who told whom what.
- **Infrastructure as Code** = you hand over **one written blueprint**. Same blueprint, three sites, three sizes. The blueprint sits in Git, so you can read who changed what and when.
- **`terraform plan`** = the architect shows you the drawing **before** a single brick is laid: *"I will add 8 things, change 1, destroy 0."* You approve the drawing, **then** it is built.
- **State** = the architect's notebook of what is already built. If the notebook is lost, he starts building a second stadium next to the first. So the notebook lives somewhere safe, and only one person may write in it at a time (**the lock**).
- **Drift** = a groundsman quietly widens the boundary rope "just this once". The blueprint no longer matches the ground. A drift check finds it.
- **Policy** = a building inspector who reads the drawing and says "no fire exit, I will not allow this" **before** you build.

```
 your repo (the blueprint)
     │  git push
     ▼
 Jenkins pipeline ── fmt+validate ── plan ── policy check ── 🙋 approve ── apply ── verify
     │                                  │         │
     │                                  ▼         ▼
     │                              saved plan   conftest says NO to "latest" images, ownerless namespaces,
     │                                           1-replica prod, runaway autoscalers
     ▼
 Terraform ──▶ your cluster:  iac-dev │ iac-staging │ iac-prod     (each: namespace + quota + network rules + RBAC + the IPL Match Day)
     │
     └── state in a Secret in the cluster (namespace tfstate), with a lock
```

## 🧰 Step 0: get ready ⭐ (3 minutes)
**First time on this machine?** Get the course (if the folder already exists, git says so and you can ignore that) and go into it. Do NOT use `--depth`: Jenkins needs the full history.
```bash
git clone https://github.com/vellankikoti/docker-k8s-zero-to-hero.git
cd docker-k8s-zero-to-hero
git pull
```
Then start it:
```bash
./cloud-native-ops/projects/infra-factory/scripts/up.sh
```
It installs the `terraform` command if you do not have it (no sudo, SHA-256 checked), a light platform (image registry), builds the IPL Match Day image **inside your cluster**, and creates the **state store** and the **runner's permissions**. It ends by checking itself. You want all ✔.

## 🏗️ Step 1: your first environment, by hand ⭐ (10 minutes)
**1. The drawing.**
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev plan
```
Read it. Every `+` is something new. ✔ The last line says `Plan: 8 to add, 0 to change, 0 to destroy.` Which 8? *(a namespace, a quota, container defaults, two network rules, a role, a binding, the app.)*
**2. Build exactly that drawing.**
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev apply
```
✔ The last line says `✔ applied`.
**3. Prove it.**
```bash
./cloud-native-ops/projects/infra-factory/scripts/verify.sh dev
```
✔ Every line has a ✔ and the last says `✔ Everything checks out.` ✖ A line with ✖ names what is missing → run it again; if it stays, read [When something is not right](#-when-something-is-not-right).
Look at what you built, with the tools you already know:
```bash
kubectl get ns iac-dev --show-labels          # owner, cost-center, env: who answers, who pays (Lab K03)
kubectl -n iac-dev get resourcequota,limitrange,networkpolicy,role,rolebinding,deploy,svc
helm ls -n iac-dev                            # empty? the release records are ConfigMaps: HELM_DRIVER=configmap helm ls -n iac-dev
```
*Why `HELM_DRIVER=configmap`?* The pipeline's robot may not read Secrets cluster-wide (least privilege, Lab K14), and Helm normally stores releases in Secrets. So here it uses ConfigMaps. A real design decision, written in [`providers.tf`](../infra-repo/terraform/providers.tf).

## 📖 Step 2: read the blueprint ⭐ (10 minutes)
| File | What it says |
|---|---|
| [`terraform/main.tf`](../infra-repo/terraform/main.tf) | the whole environment in two blocks: *a place* (module `environment`) and *the app* (module `app`) |
| [`modules/environment/main.tf`](../infra-repo/terraform/modules/environment/main.tf) | the **landing zone**: namespace (Pod Security `restricted`), quota, defaults, default-deny network, an on-call role |
| [`modules/app/main.tf`](../infra-repo/terraform/modules/app/main.tf) | the app = the **same Helm chart** the pipeline uses; Terraform decides where and how big |
| [`envs/dev.tfvars`](../infra-repo/terraform/envs/dev.tfvars) vs [`prod.tfvars`](../infra-repo/terraform/envs/prod.tfvars) | **only the numbers differ**: replicas, autoscaling, quota. One blueprint, three sizes. |
| [`versions.tf`](../infra-repo/terraform/versions.tf) | the **backend**: where the notebook (state) lives |

**Look inside the notebook (state) and its lock:**
```bash
kubectl -n tfstate get secret,lease           # tfstate-default-iac-dev  (the state)   lock-tfstate-default-iac-dev  (the lock)
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev status
```
Why a **module**? `environment` is written once and used for dev, staging and prod. Why a **Secret in the cluster** for state? A laptop file is lost with the laptop and cannot be locked; here it is shared, backed up with the cluster, and locked.

## ✏️ Step 3: change something safely, then catch a hand-edit ⭐ (10 minutes)
**A planned change.** Give dev more room: the quota says `pods = 6`; make it 8. One command edits the file (and removes the backup copy `sed` makes):
```bash
sed -i.bak 's/pods *= *6/pods = 8/' cloud-native-ops/projects/infra-factory/infra-repo/terraform/envs/dev.tfvars && rm cloud-native-ops/projects/infra-factory/infra-repo/terraform/envs/dev.tfvars.bak
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev plan
```
✔ `Plan: 0 to add, 1 to change, 0 to destroy.` and the only change is `"pods" = "6" -> "8"`: nothing else is touched.
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev apply
```
```bash
kubectl -n iac-dev get resourcequota environment-budget -o jsonpath='{.spec.hard.pods}'; echo
```
✔ It prints `8`.
🔙 **Undo** (the file goes back to what the course ships, then Terraform follows). Do this before the hand-edit below:
```bash
git checkout -- cloud-native-ops/projects/infra-factory/infra-repo/terraform/envs/dev.tfvars
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev plan
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev apply
```
✔ The quota prints `6` again (same `kubectl ... jsonpath` command as above).

**A hand-edit (ClickOps).** Someone "just fixes it quickly":
```bash
kubectl -n iac-dev patch resourcequota environment-budget --type=merge -p '{"spec":{"hard":{"pods":"60"}}}'
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev drift
```
✔ A diff `"pods" = "60" -> "6"` and the line `• DRIFT: someone changed the cluster by hand`. The exit code is 2 (`echo $?` right after prints `2`).
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev plan
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev apply
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev drift
```
✔ `✔ no drift: the cluster matches the code` (exit code 0). The blueprint won; the hand-edit is undone.
In real teams a scheduled job runs the drift check every night and tells a human. In Step 6 the pipeline has a `drift-check` action that does exactly this.

## 🛂 Step 4: the building inspector ⭐ (10 minutes)
The rules are in [`policy/plan.rego`](../infra-repo/policy/plan.rego): no namespace without an **owner** and **cost-center**, no image tagged `latest`, prod needs **≥ 2 replicas and a PodDisruptionBudget**, the autoscaler **ceiling is 10**. They read the plan as JSON:
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev plan
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev policy
```
✔ `8 tests, 7 passed, 1 warning, 0 failures` and `✔ the inspector approves the plan` (the warning is about tracing: fine). Now try to break the rules **in a throwaway experiment file** (nothing committed; `/tmp` is outside the repo):
```bash
printf 'replicas = 1\nautoscaling = { enabled = true, min = 2, max = 20, cpu = 70 }\n' > /tmp/bad.tfvars
```
```bash
EXTRA_VAR_FILE=/tmp/bad.tfvars ./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh prod plan
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh prod policy
```
```
FAIL - ... autoscaling maxReplicas 20 is above the allowed 10
FAIL - ... production must run at least 2 replicas
8 tests, 5 passed, 1 warning, 2 failures, 0 exceptions
```
✔ Two FAIL lines. **Nothing was built.** The inspector stopped it at the drawing. ✖ No FAIL? → did the `printf` line run? Check `cat /tmp/bad.tfvars`. Also run the policy's own unit tests:
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh dev policy-test
```
✔ `9 tests, 9 passed, 0 warnings, 0 failures`. Then add **your own rule**: for example *"a namespace named `iac-prod` must have a ResourceQuota with at least 4 pods"*. Write it, add a test, run both.

## 🚀 Step 5: dev → staging → prod ⭐ (10 minutes)
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh staging plan
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh staging apply
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh prod plan
```
```bash
./cloud-native-ops/projects/infra-factory/infra-repo/scripts/tf.sh prod apply
```
✔ Each plan says `Plan: 8 to add, 0 to change, 0 to destroy.` and each apply ends `✔ applied`. Now check all three environments at once:
```bash
./cloud-native-ops/projects/infra-factory/scripts/verify.sh
```
✔ Three `Environment:` blocks (dev, staging, prod), then `✔ Everything checks out.`
```bash
kubectl get ns -l app.kubernetes.io/managed-by=terraform --show-labels | cut -c1-120
```
Compare `kubectl -n iac-dev get deploy` with `kubectl -n iac-prod get deploy,hpa,pdb`. Same chart, different tfvars: prod has 2+ Pods, an **autoscaler** and a **PodDisruptionBudget**. That is the whole promise of IaC: *the environments differ only where you wrote down that they differ*.

## 🏭 Step 6: the pipeline (30 minutes, needs the full platform)
Now let a robot do it, with a human approval in the middle.
```bash
./cloud-native-ops/projects/infra-factory/scripts/up.sh --pipeline     # Jenkins + Git server + YOUR ~/infra repo + the job
./cicd-observability/scripts/forward.sh start                         # opens Jenkins (8081) and the Git server (3001)
```
Open Jenkins http://localhost:8081 (login `admin` / `z2h-jenkins`) → click **infra-terraform**.
**The first run is automatic** (Jenkins only learns the parameters by running once). ✔ It ends green with `👋 First run: the parameters are now registered. Nothing was changed.` ✖ Still running after 2 minutes? → wait; the first run pulls the build Pod's images. Then in the left menu click **Build with Parameters**.

| Field | What it does | Leave as |
|---|---|---|
| **TARGET_ENV** | which environment: `dev`, `staging`, `prod` | per row below |
| **ACTION** | `plan-only` changes nothing; `plan-and-apply`; `drift-check`; `destroy` | per row below |
| **IMAGE_TAG** | the app version Terraform runs (never `latest`) | `1.0.0` (the image `up.sh` built) |
| **REQUIRE_APPROVAL** | ticked = the build stops and waits for you; prod always waits | ticked |

When a build says **Input requested**, open the build, click **Apply**. Try these, in this order (each takes 30 to 90 seconds):

| Try | Parameters | What you see (measured on a laptop) |
|---|---|---|
| a safe look | `TARGET_ENV=dev` `ACTION=plan-only` | green; `No changes. Your infrastructure matches the configuration.`; policy `8 tests, 7 passed, 1 warning, 0 failures` |
| a real change | `TARGET_ENV=dev` `ACTION=plan-and-apply` | plan → policy → **⏸ Approval** (click **Apply**) → apply → verify; green |
| the inspector says no | `IMAGE_TAG=latest` with `plan-and-apply` | **red** at *Policy check*: `image tag "latest" is not allowed`; *Approval* and *Apply* are skipped: nothing changed, nobody was asked |
| catch a hand-edit | run this first, then `ACTION=drift-check`: `kubectl -n iac-dev patch resourcequota environment-budget --type=merge -p '{"spec":{"hard":{"pods":"60"}}}'` | **red**; the log shows `"pods" = "60" -> "6"` and `• DRIFT: someone changed the cluster by hand`. Undo: run `plan-and-apply` (approve): the code wins |
| a new version | first `./cloud-native-ops/scripts/ensure-match-image.sh 1.0.1` (about 1 minute), then `IMAGE_TAG=1.0.1` with `plan-and-apply` | green; check: `kubectl -n iac-dev get deploy match-day -o jsonpath='{.spec.template.spec.containers[0].image}'` prints `localhost:30500/match-day:1.0.1` |

> 🔁 **Did you do Infra Factory before, so `~/infra` already exists?** `up.sh --pipeline` then says `~/infra already exists: skipping`, and your copy keeps its **old `Jenkinsfile`** (its first run ends red and its default image version may not exist) and the old chart-path setting (which makes the drift check cry wolf). Refresh the two files **without losing your other work** (this replaces any change you made to those two files yourself):
> ```bash
> cp ./cloud-native-ops/projects/infra-factory/infra-repo/Jenkinsfile ~/infra/Jenkinsfile
> ```
> ```bash
> cp ./cloud-native-ops/projects/infra-factory/infra-repo/terraform/modules/app/main.tf ~/infra/terraform/modules/app/main.tf
> ```
> ```bash
> git -C ~/infra commit -am "the course's newest Jenkinsfile and app module"
> ```
> ```bash
> git -C ~/infra push
> ```

Read the pipeline: [`infra-repo/Jenkinsfile`](../infra-repo/Jenkinsfile). It runs the **same** `scripts/tf.sh` you ran by hand, in a Pod whose identity is `terraform-runner`: [`platform/00-tfstate-and-runner.yaml`](../platform/00-tfstate-and-runner.yaml) shows what it may and may not do (it can build namespaces; it **cannot** touch nodes or read Secrets elsewhere: `verify.sh` proves both). Change something in `~/infra`, `git commit`, `git push`, and run the job again: **change management with a trail**.

**The image's life** is part of this loop too: *build* (Kaniko, in the Ship It project) → *tag* (a version, never `latest`) → *scan* (Trivy) → *deploy by tag* (this pipeline) → *roll back by tag* (put the old tag back in Git, run again).

## 🧯 When something is not right
| You see | What it means |
|---|---|
| `terraform: command not found` | `./cloud-native-ops/projects/infra-factory/infra-repo/scripts/install-terraform.sh`, then the `export PATH` line it prints |
| `namespaces "tfstate" not found` | you skipped `up.sh` |
| `Error acquiring the state lock` | another apply is running (or one was killed). Look: `kubectl -n tfstate get lease`. If you are sure nothing runs: `kubectl -n tfstate delete lease lock-tfstate-default-iac-dev` |
| `apply` says *no saved plan* | by design: run `plan` first. A saved plan is single-use, so what you reviewed is what runs |
| pods stay `ImagePullBackOff` | the image is missing: `./cloud-native-ops/scripts/ensure-match-image.sh` |
| `forbidden` when the **pipeline** runs | the runner lacks a permission the code now needs: add it to `platform/00-tfstate-and-runner.yaml` **in a reviewed change**, not by hand |
| the Jenkins job is missing | `up.sh --pipeline` creates it; or re-run `scripts/new-infra-repo.sh ~/infra2` |

## 🧹 Clean up
```bash
./cloud-native-ops/projects/infra-factory/scripts/cleanup.sh              # destroys every environment THROUGH Terraform, then removes the state store and the runner's permissions
./cloud-native-ops/projects/infra-factory/scripts/cleanup.sh --keep-platform   # only the environments
```
It checks that the namespaces are really gone. (Your repo copy is the folder `~/infra`: delete it yourself with `rm -rf ~/infra` if you want; the Git server's copy goes with `./cicd-observability/scripts/k8s-down.sh`.)

## ✅ What you can now say in an interview
*"I define environments as Terraform modules with per-environment variables and remote, locked state. Plans are saved, policy-checked with OPA/conftest, approved by a human and applied from a pipeline running under a least-privilege identity. I detect drift on a schedule."*
