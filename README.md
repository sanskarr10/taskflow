# TaskFlow 2.0

A team task-management app: FastAPI + MySQL backend, dependency-free vanilla-JS frontend served by Express,
with the delivery tooling around it (Docker, Kubernetes, Terraform, Ansible, GitHub Actions, Jenkins).

## Features

- **Workspaces and roles.** Every user gets a personal workspace and can create or join more. Roles: viewer, member, admin, owner.
- **Board and list views** with drag-and-drop, search, assignee/priority/overdue filters, tags, due dates.
- **Collaboration.** Assignees (workspace members only), task comments, a per-workspace activity feed.
- **Insights.** Created vs completed chart, workload per person, open work by priority, average cycle time.
- **Safe concurrent editing.** Tasks carry a version; a stale save returns 409 and the UI offers "Load the latest version".
- **Security.** JWT with revocable sessions (password change and "sign out everywhere" invalidate old tokens), bcrypt, account lockout, strict CSP, non-members get 404 so ids cannot be probed, CSV export neutralises spreadsheet formulas.
- **Operations.** Alembic migrations (safe with several replicas starting at once on MySQL), `/health`, `/ready`, Prometheus `/metrics`, JSON logs with `X-Request-ID`.

| Action | viewer | member | admin | owner |
|---|:-:|:-:|:-:|:-:|
| Read tasks, comments, activity | yes | yes | yes | yes |
| Create/edit tasks, comment | | yes | yes | yes |
| Delete a task | | own | any | any |
| Manage members, export CSV, clear completed, rename | | | yes | yes |
| Delete the workspace | | | | yes |

## Run locally with Docker Compose

```bash
cp .env.example .env     # set JWT_SECRET
docker compose up --build
# app: http://localhost:3000   API docs: http://localhost:8000/docs
docker compose --profile monitoring up   # adds Prometheus :9090 and Grafana :3001
```

Migrations run automatically on backend start (`AUTO_MIGRATE=true`). To run them yourself: `cd backend && alembic upgrade head`.

## Run the backend without Docker (SQLite for quick dev)

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
python scripts/seed_demo.py          # optional: alice / bob / carol, password demo-password-1
ruff check . && pytest --cov=app
cd ../frontend && npm install && npm start && npm test
```

## API

Everything except auth is scoped to a workspace: `/api/workspaces/{id}/...`. Interactive docs at `/docs`.

| Endpoint | Purpose |
|---|---|
| `POST /api/auth/register`, `/login` | Create account, get token (lockout returns 429 with `Retry-After`) |
| `GET/PATCH /api/auth/me`, `PUT /password`, `POST /logout-all` | Profile and session control |
| `GET/POST /api/workspaces`, `GET/PATCH/DELETE /{id}` | Workspaces |
| `GET/POST /{id}/members`, `PATCH/DELETE /{id}/members/{user}` | Team and roles |
| `GET /{id}/activity` | Audit feed (`limit`, `offset`, `task_id`) |
| `GET/POST /{id}/tasks` | List (`status`, `priority`, `assignee`, `q`, `overdue`, `today`, `sort`, `limit`, `offset`) and create |
| `GET/PATCH/DELETE /{id}/tasks/{task}` | Read, update (send `expected_version`), delete |
| `GET/POST/DELETE /{id}/tasks/{task}/comments` | Comments |
| `GET /{id}/tasks/stats`, `/tags`, `/export.csv` | Insights, tag counts, CSV export |

This is a breaking change from 1.x (which used `/api/tasks`). Existing databases are migrated automatically and
each user's old tasks move into their personal workspace.

## Deploy to Kubernetes

1. Push images (CI does this automatically) and replace `YOUR_GITHUB_USER` in `k8s/20-backend.yaml` and `k8s/30-frontend-ingress.yaml`.
2. Edit the secrets in `k8s/00-namespace-secrets.yaml` (or create the Secret separately) and the Ingress host.
3. Set a real `JWT_SECRET` (32+ characters). The backend runs with `ENVIRONMENT=production` and refuses to start with the placeholder, so the pods crash-loop until you do. This is intentional.
4. `kubectl apply -f k8s/`

The manifests include a PodDisruptionBudget, a NetworkPolicy (only the frontend reaches the API), non-root and read-only-filesystem security contexts, and Prometheus scrape annotations. NetworkPolicy only takes effect if your cluster's CNI enforces it.

## Provision AWS with Terraform

```bash
cd terraform
terraform init
terraform apply
terraform output -raw database_url    # use as DATABASE_URL in the k8s Secret (and drop k8s/10-mysql.yaml)
$(terraform output -raw kubeconfig_command)
```

Note: this creates billable resources (EKS, NAT gateway, RDS). Run `terraform destroy` when done.

## Deploy to a VM with Ansible

Edit `ansible/inventory.ini` and `repo_url` in `ansible/playbook.yml`, then:

```bash
ansible-playbook -i ansible/inventory.ini ansible/playbook.yml
```

## CI/CD

- **GitHub Actions** (`.github/workflows/ci-cd.yml`): runs backend/frontend tests and Terraform validation on every push/PR; on `main` builds and pushes images to GHCR, then deploys to Kubernetes. Required secret: `KUBE_CONFIG` (base64 kubeconfig).
- **Jenkins** (`Jenkinsfile`): same flow. Required credentials: `ghcr-credentials` (username/password) and `kubeconfig` (secret file).

## Not included yet

SSO/OIDC, refresh tokens, email invitations, per-IP rate limiting, Helm chart, GitOps. The Docker, Kubernetes,
Terraform, Ansible and CI files have not been run end to end; backend tests run against SQLite and MariaDB 10.11.
