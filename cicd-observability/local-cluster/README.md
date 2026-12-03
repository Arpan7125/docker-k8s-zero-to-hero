# 💻 Run every project on your own computer (kind)

**Best way to learn.** Browser labs (Killercoda, iximuz) are small and disappear after an hour. On your own computer the cluster lives **until you stop it**: break things, come back tomorrow, `pause` it when you go for chai.

> 🧠 **kind** = *Kubernetes IN Docker*. It runs a whole Kubernetes node as one Docker container. Same `kubectl`, same `helm`, same projects. Delete it any time; nothing is left behind.

## ✅ Step 1: Docker must be installed and running
| Your computer | Do this |
|---|---|
| **macOS** | Install [Docker Desktop](https://www.docker.com/products/docker-desktop/), open it, wait for **Engine running** |
| **Windows** | Install Docker Desktop (WSL2 backend) and an **Ubuntu (WSL2)** terminal. Run everything below **inside the Ubuntu terminal** |
| **Linux** | Install [Docker Engine](https://docs.docker.com/engine/install/) and add yourself to the `docker` group |

Give Docker enough room: **Docker Desktop → Settings → Resources → Memory 6 GB (8 GB is better), CPUs 4**, then *Apply & restart*. (Linux uses the real machine memory, nothing to set.)

## ✅ Step 2: get the course and ask the computer if it is ready
```bash
git clone https://github.com/vellankikoti/docker-k8s-zero-to-hero.git
cd docker-k8s-zero-to-hero
git pull
./cicd-observability/scripts/local-cluster.sh check
```
It **changes nothing**. It prints a ✔ or ✖ for Docker, memory, CPUs, free disk, the ports the browser doors need, and **which projects fit**:
```
  ✔ Infra Factory   (Terraform)      fits (needs ~800 MiB, you have ~7100 MiB)
  ✔ See Everything  (observability)  fits ...
```
Fix every ✖ it shows (each one says how), then run it again until it ends with `✔ This computer can run the projects.`

## ✅ Step 3: create the cluster (3 to 5 minutes the first time)
```bash
./cicd-observability/scripts/local-cluster.sh up
```
It installs `kind`, `kubectl` and `helm` for you if they are missing (into `~/.local/bin`, no sudo, checksums verified), creates a cluster named **z2h**, and points `kubectl` at it. At the end you see the exact command for each project. Check yourself:
```bash
kubectl get nodes          # one node, STATUS Ready
```
If a new terminal says `kubectl: command not found`, run `export PATH="$HOME/.local/bin:$PATH"` (add it to `~/.bashrc` or `~/.zshrc` to keep it).

## ✅ Step 4: run a project (ONE at a time)
Each project's README has all the steps. Start commands:
| Project | Start | Needs |
|---|---|---|
| [Infra Factory](../../cloud-native-ops/projects/infra-factory/README.md) (Terraform, hands-on) | `./cloud-native-ops/projects/infra-factory/scripts/up.sh --basic` (stages 1 to 6), then `up.sh` for stage 7 on | ~0.8 GB |
| [See Everything](../projects/see-everything/README.md) (observability) | `./cicd-observability/projects/see-everything/scripts/up.sh` | ~1.5 GB |
| [Production Ready](../../cloud-native-ops/projects/production-ready/README.md) (operations) | `./cloud-native-ops/projects/production-ready/scripts/up.sh` | ~1.5 GB |
| [Ship It](../projects/ship-it/README.md) (CI/CD, Jenkins) | `./cicd-observability/scripts/k8s-up.sh` | ~2 GB |

When you finish a project, run **its** `cleanup.sh` (the README says which) **before** starting the next one.

## 🚪 Step 5: open the doors in your browser
After a project's `up.sh` has printed its ✔ lines:
```bash
./cicd-observability/scripts/forward.sh start observability      # for See Everything
./cicd-observability/scripts/forward.sh start                    # for Ship It
```
Then open the address in your browser. On your own computer it is always `http://localhost:PORT`:
| Door | Address | Login |
|---|---|---|
| Grafana (dashboards) | http://localhost:3000 | `admin` / `z2h-grafana` |
| Prometheus | http://localhost:9090 | none |
| Alertmanager | http://localhost:9093 | none |
| Jaeger (traces) | http://localhost:16686 | none |
| Inbox (Mailpit) | http://localhost:8025 | none |
| The Chai Stall app | http://localhost:8083 | none |
| Jenkins | http://localhost:8081 | `admin` / `z2h-jenkins` |
| Git server (Gitea) | http://localhost:3001 | `z2h` / `z2h-gitea-pass` |
| Staging / Production app | http://localhost:8082 / http://localhost:8090 | none |

`./cicd-observability/scripts/forward.sh status` shows which doors are open. `... forward.sh stop` closes them. A door that says *not installed* belongs to a project you have not started.

## ⏸️ Take a break, come back, start over
```bash
./cicd-observability/scripts/local-cluster.sh pause      # stops the cluster, frees the memory, KEEPS everything
./cicd-observability/scripts/local-cluster.sh resume     # back where you were (reopen the doors with forward.sh start)
./cicd-observability/scripts/local-cluster.sh status     # is it running? which context? which doors?
./cicd-observability/scripts/local-cluster.sh down -y    # delete the cluster and everything in it
```
Restarted your computer or Docker? Run `resume`. Built something nice and want a clean slate? `down -y` then `up`.

## 🧯 When something is not right
| You see | What it means |
|---|---|
| `check` says **memory ... too little** | Docker Desktop → Settings → Resources → Memory → 6 GB → *Apply & restart* |
| `check` says a **port is already used** | another program (or an old `forward.sh`) holds it: `./cicd-observability/scripts/forward.sh stop`, or close that program |
| `kind could not create the cluster` | Docker has too little memory, or an old half-made cluster exists: `local-cluster.sh down -y`, then `up` |
| `Unable to connect to the server` | the cluster is paused or Docker is stopped: start Docker, then `local-cluster.sh resume` |
| the wrong cluster is used | `kubectl config use-context kind-z2h` |
| a Pod stays `Pending` or restarts | memory: close other apps, give Docker more, or `cleanup.sh` the previous project |
| `Cannot connect to the Docker daemon` | Docker is not running: start Docker Desktop |

## 📝 Honest notes
- This is a **learning setup**: one node, small sizes (see the demo note in each project). Production gets several nodes and far more memory.
- The projects are tested in CI on a kind cluster made by this very script (Infra Factory end to end). The other three projects have been run on lab clusters; running them on kind on your computer is the first time for most of you, so if a ✖ appears, copy that line and what follows it and ask.
