# 🏁 Infra Factory: learn Terraform by building the IPL Match Day environments yourself

> ⏱ about 3 hours (each stage stands alone: stop and resume any time) · 🟡→🔴 · Needs: any cluster from the Kubernetes labs and `kubectl`. Stages 7 and 8 also need `helm` and Docker.
> **You write the Terraform. You type the real `terraform` commands.** No wrapper script does it for you. By the end you will have built, changed, broken, repaired, refactored, adopted and destroyed real infrastructure, from files **you** wrote.

## 🎯 What you will be able to do, and say in an interview
| Stage | You will… | So you can say |
|---|---|---|
| 1 | write your first resource and run `init → fmt → validate → plan → apply` | "I know the core Terraform loop and what each command is for." |
| 2 | use variables, locals and outputs, and read a plan that says **forces replacement** | "I can read a plan and spot a change that would destroy something." |
| 3 | build a safe **landing zone** (namespace, quota, defaults, network rule), then catch a **hand-edit (drift)** | "I detect and repair configuration drift." |
| 4 | move state from your laptop into the cluster and watch the **lock** refuse a second writer | "I know why remote, locked state matters." |
| 5 | refactor into a **module** with `moved` blocks (nothing rebuilt) and make dev, staging and prod from one map | "I design reusable modules and refactor without downtime." |
| 6 | **import** something a colleague built by hand | "I can bring existing infrastructure under code." |
| 7 | deploy the containerised app with the **Helm provider**, sized per environment | "I provision the platform *and* release the app with Terraform." |
| 8 | write a **policy** that refuses a bad plan before it touches the cluster | "I put guardrails in front of `apply`." |
| 9 | see a **pipeline** run the same commands with a human approval | "I know how infrastructure changes are reviewed and approved." |
| 10 | `terraform destroy` and prove it is gone | "I can tear down cleanly and verify it." |

## 🧠 The story, in one cricket league
You run the servers for one **IPL Match Day** app. It works. Now you want **three** copies: a practice one (dev), a rehearsal one (staging), the real one (prod).

- **ClickOps** = you walk to each stadium and tell the groundsmen what to build. Each ground comes out a little different, and nobody remembers who told whom what.
- **Infrastructure as Code** = you hand over **one written blueprint**, kept in Git. Same blueprint, three sizes. You can read who changed what, and when.
- **`terraform plan`** = the architect shows you the **drawing before a single brick is laid**: *"I will add 4, change 1, destroy 0."* You approve the drawing, then it is built.
- **State** = the architect's notebook of what is already built. Lose it and he builds a second stadium next to the first.
- **Drift** = a groundsman quietly widens the boundary rope "just this once". The blueprint no longer matches the ground.

Your job here: **be that platform engineer.** Everything you build lives in your Kubernetes cluster, so it costs nothing and you can see every result with `kubectl`.

## 🧭 Before you begin (30 seconds)
```bash
git clone https://github.com/vellankikoti/docker-k8s-zero-to-hero.git     # skip if you already have it. Do NOT use --depth
cd docker-k8s-zero-to-hero
git pull
kubectl get nodes                                                          # every node must say Ready
./cloud-native-ops/projects/infra-factory/scripts/up.sh --basic            # installs the terraform program + a place for its state (about 1 minute)
```
That script gives you only what you **cannot** write yourself, like the cloud account and storage bucket a company hands you on day one. **Everything else you write.**

Make your working folder and **keep one terminal in it for every `terraform` command**:
```bash
mkdir -p ~/ipl-infra
cd ~/ipl-infra
export PATH="$HOME/.local/bin:$PATH"        # so this terminal finds terraform (up.sh put it in ~/.local/bin)
terraform version
```
> 🧭 **How to read this guide.** Each stage: **🎬 the situation → ✍️ write → ▶ run → 👀 what you should see → 🔍 understand → ✅ check.** Stuck? `./cloud-native-ops/projects/infra-factory/scripts/check.sh N` says what is missing, and the finished files for each stage are in [`solutions/stage-N/`](solutions/). Names, IDs and times in the outputs below will differ on your machine.
> 📝 This is a lab: values like `CC-1001` are made up, and the app runs at demo size. Real teams use bigger numbers and a shared remote state.

---
## Stage 1: Your first resource (20 min)
🎬 **The situation.** The league's app needs its first environment: `dev`. It must be labelled with **who owns it** and **who pays**, so nobody has to guess at 3 a.m.

🧠 **The idea.** A Terraform file *describes* what you want. Terraform compares it with what exists and does only the difference.

✍️ **Write** one file, `~/ipl-infra/main.tf`. It has three parts: *which tools* (`terraform`/`required_providers`), *which cluster* (`provider`), and *what you want* (`resource`).

📄 **`main.tf`**
<!--file stage-1/main.tf-->
```hcl
terraform {
  required_version = ">= 1.5.0"

  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.35"
    }
  }
}

provider "kubernetes" {
  config_path = "~/.kube/config"
}

resource "kubernetes_namespace_v1" "env" {
  metadata {
    name = "ipl-dev"

    labels = {
      "z2h/owner"       = "ipl-platform-team"
      "z2h/cost-center" = "CC-1001"
      "z2h/env"         = "dev"
    }
  }
}
```

▶ **Run** the core loop, one command at a time. Read each answer before the next command:
```bash
terraform init          # 1. download the "kubernetes" plugin
terraform fmt           # 2. tidy the file (prints the files it changed; nothing printed = already tidy)
terraform validate      # 3. is it valid? (no cluster needed)
terraform plan          # 4. THE DRAWING: what will Terraform do?
```
👀 **You should see** from `plan` (the heart of it):
```
  # kubernetes_namespace_v1.env will be created
  + resource "kubernetes_namespace_v1" "env" {
      + metadata {
          + labels = {
              + "z2h/cost-center" = "CC-1001"
              + "z2h/env"         = "dev"
              + "z2h/owner"       = "ipl-platform-team"
            }
          + name   = "ipl-dev"
  ...
Plan: 1 to add, 0 to change, 0 to destroy.
```
Nothing exists yet: confirm it with `kubectl get ns ipl-dev` (it says *not found*). Now build exactly that drawing:
```bash
terraform apply         # type  yes  when it asks
kubectl get ns ipl-dev --show-labels
```
```
Apply complete! Resources: 1 added, 0 changed, 0 destroyed.

NAME       STATUS   AGE   LABELS
ipl-dev   Active   5s    kubernetes.io/metadata.name=ipl-dev,z2h/cost-center=CC-1001,z2h/env=dev,z2h/owner=ipl-platform-team
```

🔍 **Understand: run it again.** 🔮 *Predict first:* what will `terraform plan` say now?
```bash
terraform plan
```
<details><summary>Answer</summary>

`No changes. Your infrastructure matches the configuration.` Terraform is **idempotent**: it does only the difference, and the difference is zero. This is what makes it safe to run again and again.
</details>

Now look at Terraform's memory, the **state**:
```bash
ls                         # main.tf  terraform.tfstate  .terraform  .terraform.lock.hcl
terraform state list       # kubernetes_namespace_v1.env
terraform show             # what Terraform believes exists, with every attribute
```
| File | What it is |
|---|---|
| `terraform.tfstate` | the **notebook**: what Terraform built. Right now it is a file on **your laptop** (we fix that in Stage 4) |
| `.terraform/` | the downloaded plugins (do not commit it) |
| `.terraform.lock.hcl` | the exact plugin versions, so everyone on the team gets the same ones (**do** commit it) |

✅ **Check:** `./cloud-native-ops/projects/infra-factory/scripts/check.sh 1`
💡 **You just learned:** `init → plan → apply` · Terraform shows the drawing **before** it builds · applying twice changes nothing · where the state lives.

---
## Stage 2: Variables, outputs, and a plan that warns you (15 min)
🎬 **The situation.** Staging and prod will need the same file with different values. Hard-coding `ipl-dev` will not do.

🧠 **The idea.** A **variable** is an input, a **local** is a named calculation, an **output** is a result you can read afterwards. Teams split a project into the usual files: `versions.tf`, `variables.tf`, `main.tf`, `outputs.tf`.

✍️ **Write** three new files and **replace** `main.tf` with the short version (the tool blocks moved to `versions.tf`):

📄 **`versions.tf`**
<!--file stage-2/versions.tf-->
```hcl
terraform {
  required_version = ">= 1.5.0"

  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.35"
    }
  }
}

provider "kubernetes" {
  config_path = "~/.kube/config"
}
```
📄 **`variables.tf`**
<!--file stage-2/variables.tf-->
```hcl
variable "env" {
  description = "Which environment this is: dev, staging or prod."
  type        = string
  default     = "dev"
}

variable "owner" {
  description = "The team that answers when it breaks."
  type        = string
  default     = "ipl-platform-team"
}

variable "cost_center" {
  description = "Who pays for it."
  type        = string
  default     = "CC-1001"
}
```
📄 **`main.tf`** (replace the whole file)
<!--file stage-2/main.tf-->
```hcl
locals {
  namespace = "ipl-${var.env}"
}

resource "kubernetes_namespace_v1" "env" {
  metadata {
    name = local.namespace

    labels = {
      "z2h/owner"       = var.owner
      "z2h/cost-center" = var.cost_center
      "z2h/env"         = var.env
    }
  }
}
```
📄 **`outputs.tf`**
<!--file stage-2/outputs.tf-->
```hcl
output "namespace" {
  description = "The namespace Terraform manages."
  value       = kubernetes_namespace_v1.env.metadata[0].name
}
```

▶ **Run**
```bash
terraform fmt && terraform validate
terraform plan
```
🔮 **Predict:** you only *reorganised* the code. Will Terraform want to change the namespace?
👀 **You should see:** the namespace is **not** touched (same name, same labels). The only difference is the new output:
```
Changes to Outputs:
  + namespace = "ipl-dev"
```
Outputs are stored when you apply, so apply it:
```bash
terraform apply
terraform output namespace      # "ipl-dev"
```
🔍 **Understand: the plan that warns you.** Pretend someone asks for a different environment. **Only plan; do NOT apply this:**
```bash
terraform plan -var env=staging
```
👀 **You should see** (shortened):
```
  # kubernetes_namespace_v1.env must be replaced
-/+ resource "kubernetes_namespace_v1" "env" {
      ~ metadata {
          ~ name = "ipl-dev" -> "ipl-staging" # forces replacement
  ...
Plan: 1 to add, 0 to change, 1 to destroy.
```
<details><summary>Why destroy and create?</summary>

A namespace's **name is its identity**; Kubernetes cannot rename it. So Terraform says it must **destroy `ipl-dev` and create a new one**. In a real company that could delete a database. **This is why you always read the plan.** The words to look for: `forces replacement`, `must be replaced`, `destroy`.
</details>

✅ **Check:** `./cloud-native-ops/projects/infra-factory/scripts/check.sh 2`
💡 **You just learned:** variables, locals, outputs · the usual file layout · refactoring that changes nothing shows `No changes` · how to spot a destructive change in a plan.

---
## Stage 3: The landing zone, and catching a hand-edit (25 min)
🎬 **The situation.** An environment is more than a name. Before any app lands, it needs **rules**: a fair-share limit, sensible defaults, and a locked front door.

🧠 **The idea.** One resource can refer to another (`kubernetes_namespace_v1.env.metadata[0].name`). That reference tells Terraform the **order**: the namespace first, then the things inside it.

✍️ **Write** (replace `main.tf`, and add one variable to `variables.tf`):

📄 **`variables.tf`** (replace)
<!--file stage-3/variables.tf-->
```hcl
variable "env" {
  description = "Which environment this is: dev, staging or prod."
  type        = string
  default     = "dev"
}

variable "owner" {
  description = "The team that answers when it breaks."
  type        = string
  default     = "ipl-platform-team"
}

variable "cost_center" {
  description = "Who pays for it."
  type        = string
  default     = "CC-1001"
}

variable "pod_limit" {
  description = "The most Pods this environment may run at the same time."
  type        = number
  default     = 6
}
```
📄 **`main.tf`** (replace)
<!--file stage-3/main.tf-->
```hcl
locals {
  namespace = "ipl-${var.env}"

  labels = {
    "z2h/owner"       = var.owner
    "z2h/cost-center" = var.cost_center
    "z2h/env"         = var.env
  }
}

# The place.
resource "kubernetes_namespace_v1" "env" {
  metadata {
    name   = local.namespace
    labels = local.labels
  }
}

# Fair share: the whole namespace may not run more than this many Pods.
resource "kubernetes_resource_quota_v1" "budget" {
  metadata {
    name      = "environment-budget"
    namespace = kubernetes_namespace_v1.env.metadata[0].name
  }

  spec {
    hard = {
      pods = var.pod_limit
    }
  }

  # After creating a quota the provider waits for the cluster to fill in its numbers. A busy cluster can be slow.
  timeouts {
    create = "5m"
  }
}

# Defaults for a container that forgot to say what it needs, so nothing ever runs with no limits at all.
resource "kubernetes_limit_range_v1" "defaults" {
  metadata {
    name      = "container-defaults"
    namespace = kubernetes_namespace_v1.env.metadata[0].name
  }

  spec {
    limit {
      type = "Container"

      default = {
        memory = "128Mi"
      }

      default_request = {
        cpu    = "25m"
        memory = "48Mi"
      }
    }
  }
}

# Default deny: nobody may talk to Pods in here unless a later rule allows it.
resource "kubernetes_network_policy_v1" "default_deny" {
  metadata {
    name      = "default-deny-ingress"
    namespace = kubernetes_namespace_v1.env.metadata[0].name
  }

  spec {
    pod_selector {}
    policy_types = ["Ingress"]
  }
}
```
▶ **Run**
```bash
terraform fmt && terraform validate
terraform plan
```
👀 **You should see:** `Plan: 3 to add, 0 to change, 0 to destroy.` The namespace already exists, so only the **three new things** are added: a ResourceQuota, a LimitRange and a NetworkPolicy.
```bash
terraform apply
kubectl -n ipl-dev get resourcequota,limitrange,networkpolicy
terraform state list
terraform state show kubernetes_resource_quota_v1.budget
```
```
NAME                                 AGE   REQUEST     LIMIT
resourcequota/environment-budget     10s   pods: 0/6

NAME                                      CREATED AT
limitrange/container-defaults             2026-...

NAME                                              POD-SELECTOR   AGE
networkpolicy.networking.k8s.io/default-deny-ingress   <none>   10s
```
🔍 **Understand: the hand-edit (drift).** A tired colleague "just fixes it quickly" with `kubectl`, bypassing your code:
```bash
kubectl -n ipl-dev patch resourcequota environment-budget --type=merge -p '{"spec":{"hard":{"pods":"60"}}}'
kubectl -n ipl-dev get resourcequota environment-budget       # pods: 0/60  ← the ground is now bigger than the blueprint
terraform plan
```
👀 **You should see:** Terraform **notices** and shows the difference:
```
  # kubernetes_resource_quota_v1.budget will be updated in-place
  ~ resource "kubernetes_resource_quota_v1" "budget" {
      ~ spec {
          ~ hard = {
              ~ "pods" = "60" -> "6"
  ...
Plan: 0 to add, 1 to change, 0 to destroy.
```
**This is drift:** the real world no longer matches the code. The code wins:
```bash
terraform apply
kubectl -n ipl-dev get resourcequota environment-budget       # pods: 0/6  ← put back
```
✅ **Check:** `./cloud-native-ops/projects/infra-factory/scripts/check.sh 3`
💡 **You just learned:** references create order · `state list` / `state show` · **drift** appears in `plan` and `apply` repairs it · why teams stop people editing production by hand.

---
## Stage 4: State in the cluster, and the lock (20 min)
🎬 **The situation.** Your notebook (`terraform.tfstate`) is a file on your laptop. Laptop lost? The architect forgets everything and builds a second stadium. Two people apply at once? They corrupt it. It must be **shared, safe and locked**.

🧠 **The idea.** Terraform can keep its state in a **backend**. Here the backend is a Kubernetes **Secret** in the `tfstate` namespace (made by `up.sh --basic`), and a **Lease** acts as the lock. (A company would use a cloud storage bucket: the idea is the same.)

✍️ **Write** (replace `versions.tf`: the only new lines are the `backend` block):

📄 **`versions.tf`** (replace)
<!--file stage-4/versions.tf-->
```hcl
terraform {
  required_version = ">= 1.5.0"

  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.35"
    }
  }

  # Terraform's memory now lives in a Secret INSIDE the cluster (namespace tfstate), with a Lease as the lock.
  backend "kubernetes" {
    secret_suffix = "ipl"
    namespace     = "tfstate"
    config_path   = "~/.kube/config"
  }
}

provider "kubernetes" {
  config_path = "~/.kube/config"
}
```
▶ **Run** (it will ask to copy your existing state: type `yes`):
```bash
terraform init -migrate-state
kubectl -n tfstate get secret
rm -f terraform.tfstate terraform.tfstate.backup     # the local copy is no longer the truth
terraform plan
```
👀 **You should see:** `Successfully configured the backend "kubernetes"!`, then a Secret called `tfstate-default-ipl`, and finally `No changes.` The memory moved and nothing was lost.

🔍 **Understand: the lock.** You need two terminals, both in `~/ipl-infra`.
1. **Terminal 1:** `terraform apply -var pod_limit=8`. When it asks *Do you want to perform these actions?* **do not answer.** It is holding the lock while it waits.
2. **Terminal 2:** `terraform plan`
👀 **You should see** in Terminal 2:
```
Error: Error acquiring the state lock
...
Lock Info:
  ID:        ...
  Operation: OperationTypeApply
  Who:       you@your-laptop
```
Terraform **refused a second writer**. Now type `no` in Terminal 1 (*Apply cancelled*) and run `terraform plan` in Terminal 2 again: it works, because the lock is released.
> ⚠️ `terraform force-unlock` exists for a crashed run. Use it only when you are **sure** nobody is applying.

✅ **Check:** `./cloud-native-ops/projects/infra-factory/scripts/check.sh 4`
💡 **You just learned:** why state must be remote · how to migrate it · the lock in action · what a lock error means.

---
## Stage 5: Modules, three environments, and `moved` (30 min)
🎬 **The situation.** Now staging and prod. Copy-pasting `main.tf` three times is how drift starts. You need **one blueprint used three times**, **without rebuilding dev**.

🧠 **The idea.** A **module** is a folder of Terraform you call like a function. `for_each` calls it once per environment in a map. A **`moved`** block tells Terraform "this thing is the same object, just at a new address", so nothing is destroyed.

✍️ **Write.** First the module: **the same four resources, now in their own folder** (note how `variables.tf` becomes its *inputs*):
```bash
mkdir -p modules/environment
```
📄 **`modules/environment/variables.tf`**
<!--file stage-5/modules/environment/variables.tf-->
```hcl
variable "env" {
  description = "Which environment this is: dev, staging or prod."
  type        = string
}

variable "owner" {
  description = "The team that answers when it breaks."
  type        = string
}

variable "cost_center" {
  description = "Who pays for it."
  type        = string
}

variable "pod_limit" {
  description = "The most Pods this environment may run at the same time."
  type        = number
}
```
📄 **`modules/environment/main.tf`**
<!--file stage-5/modules/environment/main.tf-->
```hcl
locals {
  namespace = "ipl-${var.env}"

  labels = {
    "z2h/owner"       = var.owner
    "z2h/cost-center" = var.cost_center
    "z2h/env"         = var.env
  }
}

# The place.
resource "kubernetes_namespace_v1" "env" {
  metadata {
    name   = local.namespace
    labels = local.labels
  }
}

# Fair share: the whole namespace may not run more than this many Pods.
resource "kubernetes_resource_quota_v1" "budget" {
  metadata {
    name      = "environment-budget"
    namespace = kubernetes_namespace_v1.env.metadata[0].name
  }

  spec {
    hard = {
      pods = var.pod_limit
    }
  }

  # After creating a quota the provider waits for the cluster to fill in its numbers. A busy cluster can be slow.
  timeouts {
    create = "5m"
  }
}

# Defaults for a container that forgot to say what it needs, so nothing ever runs with no limits at all.
resource "kubernetes_limit_range_v1" "defaults" {
  metadata {
    name      = "container-defaults"
    namespace = kubernetes_namespace_v1.env.metadata[0].name
  }

  spec {
    limit {
      type = "Container"

      default = {
        memory = "128Mi"
      }

      default_request = {
        cpu    = "25m"
        memory = "48Mi"
      }
    }
  }
}

# Default deny: nobody may talk to Pods in here unless a later rule allows it.
resource "kubernetes_network_policy_v1" "default_deny" {
  metadata {
    name      = "default-deny-ingress"
    namespace = kubernetes_namespace_v1.env.metadata[0].name
  }

  spec {
    pod_selector {}
    policy_types = ["Ingress"]
  }
}
```
📄 **`modules/environment/outputs.tf`**
<!--file stage-5/modules/environment/outputs.tf-->
```hcl
output "namespace" {
  description = "The namespace this module manages."
  value       = kubernetes_namespace_v1.env.metadata[0].name
}
```
Now the root folder: **replace** `main.tf`, `variables.tf` and `outputs.tf`, and **add** `moved.tf`:

📄 **`main.tf`** (replace)
<!--file stage-5/main.tf-->
```hcl
# One blueprint (the module), used once per environment in the map.
module "environment" {
  source   = "./modules/environment"
  for_each = var.environments

  env         = each.key
  owner       = var.owner
  cost_center = var.cost_center
  pod_limit   = each.value.pod_limit
}
```
📄 **`variables.tf`** (replace)
<!--file stage-5/variables.tf-->
```hcl
variable "owner" {
  description = "The team that answers when it breaks."
  type        = string
  default     = "ipl-platform-team"
}

variable "cost_center" {
  description = "Who pays for it."
  type        = string
  default     = "CC-1001"
}

variable "environments" {
  description = "The environments to build, and how big each one is."
  type = map(object({
    pod_limit = number
  }))
  default = {
    dev = { pod_limit = 6 }
  }
}
```
📄 **`outputs.tf`** (replace)
<!--file stage-5/outputs.tf-->
```hcl
output "namespaces" {
  description = "Every environment's namespace."
  value       = { for name, env in module.environment : name => env.namespace }
}
```
📄 **`moved.tf`**
<!--file stage-5/moved.tf-->
```hcl
# The four things we built in stage 3 now live inside the module. "moved" tells Terraform: same objects, new address.
# Without these, Terraform would DESTROY them and build new ones.
moved {
  from = kubernetes_namespace_v1.env
  to   = module.environment["dev"].kubernetes_namespace_v1.env
}

moved {
  from = kubernetes_resource_quota_v1.budget
  to   = module.environment["dev"].kubernetes_resource_quota_v1.budget
}

moved {
  from = kubernetes_limit_range_v1.defaults
  to   = module.environment["dev"].kubernetes_limit_range_v1.defaults
}

moved {
  from = kubernetes_network_policy_v1.default_deny
  to   = module.environment["dev"].kubernetes_network_policy_v1.default_deny
}
```
▶ **Run**
```bash
terraform init          # "Initializing modules..." : a module is something init must fetch
terraform fmt -recursive && terraform validate
terraform plan
```
🔮 **Predict:** you moved *everything* into a module. Will Terraform rebuild dev?
👀 **You should see:** `Plan: 0 to add, 0 to change, 0 to destroy.` with lines like `# kubernetes_namespace_v1.env has moved to module.environment["dev"]...`. Dev was **moved, not rebuilt.**

🔍 **Understand: what `moved` just saved you.** Switch it off and **only plan** (never apply this):
```bash
mv moved.tf moved.tf.off && terraform plan
mv moved.tf.off moved.tf
```
<details><summary>What do you see, and why does it matter?</summary>

`Plan: 4 to add, 0 to change, 4 to destroy.` Without `moved`, Terraform sees four resources **disappear** from the old addresses and four **appear** at the new ones, so it would **destroy dev and build a new one**. `moved` is how you refactor a live system safely. Put the file back (the second command above) and plan again: back to 0.
</details>

**Now the three environments.** The map in `variables.tf` only has dev. Override it with a values file, `terraform.tfvars`, which Terraform loads by itself:

📄 **`terraform.tfvars`**
<!--file stage-5/terraform.tfvars-->
```hcl
environments = {
  dev     = { pod_limit = 6 }
  staging = { pod_limit = 10 }
  prod    = { pod_limit = 20 }
}
```
```bash
terraform plan          # 8 to add: staging and prod, 4 things each. Dev is untouched.
terraform apply
kubectl get ns -l z2h/owner
kubectl get resourcequota -A
terraform output namespaces
```
👀 **You should see:** three namespaces (`ipl-dev`, `ipl-staging`, `ipl-prod`) and quotas of **6, 10 and 20** Pods: **same blueprint, different size, by data not by code.**
> 🧩 *Other ways teams do this:* a separate folder or state per environment, or Terraform *workspaces*. We used one map and one state because it is the simplest to see end to end. Bigger companies often prefer separate states so a mistake in staging can never touch prod.

✅ **Check:** `./cloud-native-ops/projects/infra-factory/scripts/check.sh 5`
💡 **You just learned:** modules · `for_each` · `moved` (refactor without rebuilding) · tfvars · how one blueprint becomes many environments.

---
## Stage 6: Adopt what already exists with `import` (15 min)
🎬 **The situation.** A colleague, months ago, created a namespace `ipl-legacy` by hand with `kubectl`. It is real, it is in use, and **Terraform has never heard of it.** You must bring it under code **without deleting it**.
```bash
kubectl create namespace ipl-legacy      # (playing the colleague)
```
✍️ **First, the naive way.** Describe it as a resource and apply. Create `legacy.tf` with **only** this:
```hcl
resource "kubernetes_namespace_v1" "legacy" {
  metadata {
    name = "ipl-legacy"
  }
}
```
```bash
terraform plan          # "1 to add": Terraform thinks it must CREATE it
terraform apply         # type yes ...
```
👀 **You should see** the failure: `Error: namespaces "ipl-legacy" already exists`. Terraform does not know it is the same object.

✍️ **The right way.** Replace `legacy.tf` with this: an **`import` block** says "this already exists, take it over", and the resource now also carries the owner labels it never had:

📄 **`legacy.tf`** (replace)
<!--file stage-6/legacy.tf-->
```hcl
# A colleague created this namespace by hand with kubectl. "import" tells Terraform: this already exists, take it over.
import {
  to = kubernetes_namespace_v1.legacy
  id = "ipl-legacy"
}

resource "kubernetes_namespace_v1" "legacy" {
  metadata {
    name = "ipl-legacy"

    labels = {
      "z2h/owner"       = var.owner
      "z2h/cost-center" = var.cost_center
      "z2h/env"         = "legacy"
    }
  }
}
```
```bash
terraform plan
terraform apply
kubectl get ns ipl-legacy --show-labels
```
👀 **You should see** in the plan: `1 to import` and a small `update in-place` (adding the labels). After apply: `1 imported`. The namespace was **never deleted**; it is now managed, and labelled with owner and cost centre.
> Older Terraform (before 1.5) did this with the command `terraform import ADDRESS ID`. The `import` block is the modern, reviewable version.

✅ **Check:** `./cloud-native-ops/projects/infra-factory/scripts/check.sh 6`
💡 **You just learned:** `import` adopts existing infrastructure · the plan shows what will change when you adopt it · why "just write the resource" is not enough.

---
## Stage 7: Deploy the containerised app with Terraform and Helm (30 min)
🎬 **The situation.** Environments exist. Now the **application** must run in each, **sized per environment** (1 Pod in dev, 2 in staging, 3 in prod), from the same Helm chart a pipeline would use.

🧠 **The idea.** Terraform has a Helm provider: a `helm_release` resource installs a chart. So **one tool describes both the platform and what runs on it.**

**Get ready (3 minutes, once):** the app image must exist in the in-cluster registry. This also installs a small registry and builds the IPL Match Day image *inside* your cluster:
```bash
cd ~/docker-k8s-zero-to-hero      # (your course folder: run this from where you cloned it)
./cloud-native-ops/projects/infra-factory/scripts/up.sh
cp -r cloud-native-ops/chart/match-day ~/ipl-infra/chart        # the Helm chart, into YOUR folder
cd ~/ipl-infra
```
> Built `1.0.0` on an older copy of this course and the page looks plain? Kubernetes remembers an image by its tag, so it keeps the old one. Do the "new version" step at the end of this stage (`1.0.1`): that is exactly the situation it teaches.
✍️ **Write**: replace `versions.tf` and `variables.tf` (the map gains `replicas`, and there are two image variables), replace `terraform.tfvars`, and add `app.tf`:

📄 **`versions.tf`** (replace)
<!--file stage-7/versions.tf-->
```hcl
terraform {
  required_version = ">= 1.5.0"

  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.35"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.17"
    }
  }

  backend "kubernetes" {
    secret_suffix = "ipl"
    namespace     = "tfstate"
    config_path   = "~/.kube/config"
  }
}

provider "kubernetes" {
  config_path = "~/.kube/config"
}

provider "helm" {
  kubernetes {
    config_path = "~/.kube/config"
  }
}
```
📄 **`variables.tf`** (replace)
<!--file stage-7/variables.tf-->
```hcl
variable "owner" {
  description = "The team that answers when it breaks."
  type        = string
  default     = "ipl-platform-team"
}

variable "cost_center" {
  description = "Who pays for it."
  type        = string
  default     = "CC-1001"
}

variable "environments" {
  description = "The environments to build, and how big each one is."
  type = map(object({
    pod_limit = number
    replicas  = number
  }))
  default = {
    dev = { pod_limit = 6, replicas = 1 }
  }
}

variable "image_repository" {
  description = "Where the app image lives (the registry inside your cluster)."
  type        = string
  default     = "localhost:30500/match-day"
}

variable "image_tag" {
  description = "Which version of the app to run. Never use latest."
  type        = string
  default     = "1.0.0"
}
```
📄 **`terraform.tfvars`** (replace)
<!--file stage-7/terraform.tfvars-->
```hcl
environments = {
  dev     = { pod_limit = 6, replicas = 1 }
  staging = { pod_limit = 10, replicas = 2 }
  prod    = { pod_limit = 20, replicas = 3 }
}
```
📄 **`app.tf`**
<!--file stage-7/app.tf-->
```hcl
# The application itself, released by Terraform into each environment's namespace.
resource "helm_release" "match_day" {
  for_each = var.environments

  name      = "match-day"
  namespace = module.environment[each.key].namespace
  chart     = "${path.module}/chart"
  timeout   = 300

  set {
    name  = "image.repository"
    value = var.image_repository
  }

  set {
    name  = "image.tag"
    value = var.image_tag
  }

  set {
    name  = "replicaCount"
    value = each.value.replicas
  }
}
```
▶ **Run**
```bash
terraform init          # downloads the helm plugin
terraform fmt -recursive && terraform validate
terraform plan          # 3 to add: one release per environment
terraform apply         # about 1 to 2 minutes: it waits until the Pods are Ready
```
> ⚠️ **`terraform apply` always stops and asks.** It prints the plan, then:
> ```
> Do you want to perform these actions?
>   Enter a value:
> ```
> **Type `yes` and press Enter.** Anything else (even `y`, or just Enter) means **no**: Terraform says `Apply cancelled` and builds **nothing**. That is the "asks before it acts" safety. It then waits 1 to 2 minutes for the Pods, with no output: that is normal.
👀 **You should see** (names differ):
```bash
kubectl get pods -A -l app.kubernetes.io/name=match-day
helm list -A
```
```
NAMESPACE      NAME                          READY   STATUS
ipl-dev       match-day-...-xxxxx          1/1     Running
ipl-staging   match-day-...-xxxxx          1/1     Running      (2 Pods)
ipl-prod      match-day-...-xxxxx          1/1     Running      (3 Pods)
```
**Open it:** `kubectl -n ipl-dev port-forward svc/match-day 8083:80`, then http://localhost:8083 (Killercoda or iximuz: add `--address 0.0.0.0` and open port 8083 in the lab's port panel). You see a live **RCB vs CSK** match from the Chinnaswamy: RCB batting with Kohli and the middle order, CSK bowling with Dhoni behind the stumps. There is a scoreboard, ball-by-ball commentary, a field animation, a runs-per-over chart, a fall-of-wickets list (look for the **Dhoni stumping**), and buttons to **predict the next ball** for points and a streak. At the bottom: the version and the Pod that served you.

🔍 **Understand: change the app by changing a number.**
1. In `terraform.tfvars` change dev's `replicas = 1` to `replicas = 2`, then:
```bash
terraform plan          # ~ set { ~ value = "1" -> "2" }   : only the replica count changes
terraform apply         # type  yes  when it asks
kubectl -n ipl-dev get pods          # a second Pod appears
```
(Dev may stay at 2. `check.sh 7` accepts 1 or 2 for dev. Want it back to 1? Change the number back and `terraform apply`, `yes` again.)
2. **A new version** rolls out as a rolling update. First build the new image, then apply with the new tag **for one run only**:
```bash
cd ~/docker-k8s-zero-to-hero && ./cloud-native-ops/scripts/ensure-match-image.sh 1.0.1 && cd ~/ipl-infra
terraform apply -var image_tag=1.0.1          # the plan says 3 to change: one release per environment. Type  yes
helm history match-day -n ipl-dev          # two revisions: Terraform and Helm agree
terraform apply                              # no -var: back to 1.0.0 (rolling update again). Type  yes. Do this one: the check below needs it
```
✅ **Check:** `./cloud-native-ops/projects/infra-factory/scripts/check.sh 7`
💡 **You just learned:** one tool for platform **and** application · per-environment sizing by data · a version change is a one-line plan · Terraform's view and Helm's view of a release agree.

---
## Stage 8: A policy that refuses a bad plan (25 min)
🎬 **The situation.** Plans are reviewed by humans, and humans miss things. A **robot inspector** should read every plan and refuse the dangerous ones **before** anything is built.

🧠 **The idea.** Terraform can print a plan as **JSON**. **Policy as code** (OPA/Rego, run by a tool called `conftest`) reads that JSON and applies your rules. Needs Docker (it runs `conftest` in a container).

✍️ **Write** `policy/plan.rego` (three rules; read them: each one is plain English with a `deny` in front):
```bash
mkdir -p policy
```
📄 **`policy/plan.rego`**
<!--file stage-8/policy/plan.rego-->
```rego
# Policy as code. Terraform can print what it is ABOUT to do as JSON; these rules read it and refuse a bad plan
# BEFORE anything touches the cluster.
package main

import rego.v1

# Everything the plan will create or update.
changes contains rc if {
	some rc in input.resource_changes
	rc.change.after != null
}

# 1. Every namespace says who owns it and who pays.
deny contains msg if {
	some rc in changes
	rc.type == "kubernetes_namespace_v1"
	some label in ["z2h/owner", "z2h/cost-center"]
	object.get(rc.change.after.metadata[0].labels, label, "") == ""
	msg := sprintf("%s: the namespace has no %q label (who owns it? who pays?)", [rc.address, label])
}

# 2. Never deploy an image called "latest": nobody can say which version is running.
deny contains msg if {
	some rc in changes
	rc.type == "helm_release"
	some s in rc.change.after.set
	s.name == "image.tag"
	s.value == "latest"
	msg := sprintf("%s: the image tag is \"latest\"", [rc.address])
}

# 3. Production runs at least two copies.
deny contains msg if {
	some rc in changes
	rc.type == "helm_release"
	rc.index == "prod"
	some s in rc.change.after.set
	s.name == "replicaCount"
	to_number(s.value) < 2
	msg := sprintf("%s: production must run at least 2 replicas (it has %v)", [rc.address, s.value])
}
```
▶ **Run**: make a plan, turn it into JSON, ask the inspector:
```bash
terraform plan -out=tfplan
terraform show -json tfplan > plan.json
docker run --rm -v "$PWD":/p -w /p openpolicyagent/conftest:v0.62.0 test --policy policy plan.json
```
👀 **You should see:** `0 failures` (the exact test count may differ): the inspector approves a normal plan.

🔍 **Understand: now try to sneak a mistake through.** Ask for the image tag `latest` (**plan only, never apply it**):
```bash
terraform plan -var image_tag=latest -out=tfplan
terraform show -json tfplan > plan.json
docker run --rm -v "$PWD":/p -w /p openpolicyagent/conftest:v0.62.0 test --policy policy plan.json
rm tfplan plan.json
```
👀 **You should see:** `FAIL ... the image tag is "latest"`, once per environment. **Nothing was built:** the inspector stopped it at the drawing.

🏆 **Your turn: write one more rule.** *"No environment may have a pod limit above 50."* Hint: the quota is a `kubernetes_resource_quota_v1` resource; in the JSON its value is at `rc.change.after.spec[0].hard.pods`. Add the rule, set a limit of 60 in `terraform.tfvars` (**plan only**), and watch it fail. Then put the value back.
<details><summary>A solution</summary>

```rego
deny contains msg if {
	some rc in changes
	rc.type == "kubernetes_resource_quota_v1"
	to_number(rc.change.after.spec[0].hard.pods) > 50
	msg := sprintf("%s: a pod limit above 50 is not allowed", [rc.address])
}
```
</details>

✅ **Check:** `./cloud-native-ops/projects/infra-factory/scripts/check.sh 8`
💡 **You just learned:** a plan is data you can inspect · policy as code gives a gate **before** `apply` · cheap, early, automatic.

---
## Stage 9: The same commands in a pipeline, with a human approval (30 min, optional)
🎬 **The situation.** In a company nobody applies from a laptop. A **pipeline** runs the commands and a **human clicks approve** between *plan* and *apply*.

🧠 **The idea.** Everything the pipeline does, **you already typed**:
| Pipeline stage | The command you typed |
|---|---|
| fmt + validate | `terraform fmt -check`, `terraform validate` (Stage 1) |
| plan | `terraform plan -out=tfplan` (Stages 1 and 8) |
| policy check | `conftest test` on the plan JSON (Stage 8) |
| 🙋 approval | a person reads the plan |
| apply | `terraform apply tfplan` (apply **that exact plan**) |
| verify | `kubectl` and `helm` checks (Stage 7) |

▶ **Run** (needs about 3 GB free; skip on a small lab). This installs Jenkins and a Git server and publishes the **finished reference repository** (read it in [`infra-repo/`](infra-repo/), and its story in [`docs/finished-repo-and-pipeline.md`](docs/finished-repo-and-pipeline.md)) with a Jenkins job:
```bash
cd ~/docker-k8s-zero-to-hero
./cloud-native-ops/projects/infra-factory/scripts/up.sh --pipeline
./cicd-observability/scripts/forward.sh start
```
Open Jenkins http://localhost:8081 (`admin` / `z2h-jenkins`) → **infra-terraform** → **Build with Parameters**. Try `ACTION=plan-only`, then `IMAGE_TAG=latest` (the policy refuses it), then `plan-and-apply` and press **Approve**. Read [`infra-repo/Jenkinsfile`](infra-repo/Jenkinsfile) and [`infra-repo/scripts/tf.sh`](infra-repo/scripts/tf.sh): the wrapper is about 80 lines that run **exactly the commands you typed**, so a person and a pipeline do identical steps.

✅ **Check:** `./cloud-native-ops/projects/infra-factory/scripts/check.sh 9`
💡 **You just learned:** a pipeline is your own commands plus an approval · apply the **saved** plan, so what was reviewed is what runs.

---
## Stage 10: Tear it down and prove it (10 min)
🎬 **The situation.** Done with the league. Real teams must be able to remove an environment **cleanly**, and know it is gone.
```bash
cd ~/ipl-infra
terraform destroy          # read the list, type  yes
kubectl get ns | grep ipl-           # nothing printed
terraform state list                # nothing printed: Terraform remembers nothing
```
👀 **You should see:** `Destroy complete! Resources: N destroyed.` Everything Terraform built is gone; the hand-made `ipl-legacy` went too, because you adopted it in Stage 6: **what you import, you also own.**

✅ **Check:** `./cloud-native-ops/projects/infra-factory/scripts/check.sh 10`
Last, remove the state store and everything else the project installed (safe to run twice):
```bash
cd ~/docker-k8s-zero-to-hero
./cloud-native-ops/projects/infra-factory/scripts/cleanup.sh -y
```

---
## 🏅 What you can now do
- [ ] Write Terraform from an empty folder: provider, resources, variables, outputs.
- [ ] Explain `init`, `fmt`, `validate`, `plan`, `apply`, `destroy`, and what each one changes.
- [ ] Read a plan and spot a **forces replacement** before it hurts.
- [ ] Detect **drift** and repair it with `apply`.
- [ ] Say where state lives, why it must be remote and locked, and move it with `-migrate-state`.
- [ ] Refactor into a **module** with `moved` and never rebuild what exists.
- [ ] Build **many environments** from one blueprint, sized by data.
- [ ] **Import** what someone built by hand.
- [ ] Deploy an app with the **Helm provider** and change it with a one-line plan.
- [ ] Put a **policy** in front of `apply`.
- [ ] Describe how a **pipeline** runs the same commands with an approval.

*"I define environments as Terraform modules driven by a map, with remote locked state in the cluster. I refactor with `moved` and adopt existing resources with `import`. I deploy the app through the Helm provider, gate every plan with policy as code, and apply only a reviewed, saved plan from a pipeline."*

➡️ **Next:** [Production Ready](../production-ready/README.md) takes environments like these and makes them survive a rush, a disaster and an audit.

## 🧯 When something is not right
| You see | What it means |
|---|---|
| `terraform: command not found` | `./cloud-native-ops/projects/infra-factory/scripts/up.sh --basic`, then `export PATH="$HOME/.local/bin:$PATH"` |
| `Error: Failed to query available provider packages` | the lab cannot reach the Terraform registry (`registry.terraform.io`): try another network or a local `kind` cluster ([guide](../../../cicd-observability/local-cluster/README.md)) |
| `namespaces "tfstate" not found` | you skipped `up.sh --basic` |
| `Error acquiring the state lock` | someone (or an interrupted run) holds it. In Stage 4 that is the lesson. Otherwise check `kubectl -n tfstate get lease`; only if you are **sure** nothing runs: `terraform force-unlock <ID from the error>` |
| `Quotas don't match after creation` | a busy cluster was slow to fill in the quota: run `terraform apply` again |
| Plan wants to **destroy** something you did not expect | **stop and read it.** A missing `moved` block, or a changed name, are the usual causes. Never apply a plan you do not understand |
| Stage 7 `ImagePullBackOff` | the app image is missing: `./cloud-native-ops/scripts/ensure-match-image.sh` |
| You want to start a stage over | copy its finished files: `cp -r cloud-native-ops/projects/infra-factory/solutions/stage-N/. ~/ipl-infra/` |

## 🧹 Clean up
```bash
./cloud-native-ops/projects/infra-factory/scripts/cleanup.sh -y      # destroys what your Terraform built, then removes the state store
```
It destroys through **your own** `~/ipl-infra` first (so the state agrees), sweeps anything left, and checks that the namespaces are really gone. Your `.tf` files stay in `~/ipl-infra`: they are yours.

## 📁 What is where
```
infra-factory/
├── README.md              this journey
├── solutions/stage-1 … 8  the finished files for each stage (the README's code blocks are generated from these, and CI runs them)
├── scripts/               up.sh --basic (terraform + state store) · check.sh N · cleanup.sh
├── infra-repo/            the FINISHED repository used by the pipeline (Stage 9) and by Production Ready
├── platform/              what the cluster needs once (state store, the pipeline runner's permissions)
├── docs/                  the story of the finished repo and its pipeline
└── tests/                 journey-test.sh (CI runs every stage with real Terraform) · sync-readme.py
```
