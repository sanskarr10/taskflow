# TaskFlow

A task-management web app and REST API that puts a full backend/DevOps stack to work end to end.

| Layer | Tech |
|---|---|
| API | Python, FastAPI, SQLAlchemy, JWT auth (bcrypt) |
| Database | MySQL 8 |
| Frontend | Node.js (Express) serving a small JS UI and proxying `/api` |
| Containers | Docker, Docker Compose |
| Orchestration | Kubernetes (Deployments, HPA, StatefulSet, Ingress, probes) |
| CI/CD | GitHub Actions and Jenkins (test, build, push, deploy) |
| Cloud / IaC | Terraform on AWS (VPC, EKS, RDS MySQL, ECR); Ansible for VM deploys |

## Features

- **Tasks:** title, description, status (To do, In progress, Done), priority (low, medium, high), due date and up to 8 tags.
- **Board and list views:** drag cards between columns on the board, or tick tasks off in the list.
- **Pipeline strip:** shows how work splits across the three stages, with overdue, due today and due this week counts.
- **Search, filter, sort:** search titles and descriptions, filter by priority, tag or stage, show only overdue tasks, and sort by date, due date, priority or title.
- **Quality of life:** dark mode, keyboard shortcuts (`/` search, `n` new task), undo after deleting a task, clear all completed tasks.
- **Account:** change password, download all tasks as CSV.
- **Existing databases keep working:** columns added in this version are created automatically on startup.

## Architecture

```
Browser -> Node/Express frontend (:3000) --/api--> FastAPI backend (:8000) -> MySQL
```

## Run locally with Docker Compose

```bash
cp .env.example .env        # edit secrets
docker compose up --build
```

- UI: http://localhost:3000
- API docs (Swagger): http://localhost:8000/docs

## Run the backend without Docker (SQLite for quick dev)

```bash
cd backend
pip install -r requirements.txt
DATABASE_URL=sqlite:///./dev.db uvicorn app.main:app --reload
pytest -q                   # 15 tests, use SQLite, no MySQL needed
```

## API

| Method | Path | Description |
|---|---|---|
| POST | `/api/auth/register` | Create an account (JSON: email, password) |
| POST | `/api/auth/login` | Get a JWT (form: username=email, password) |
| GET | `/api/auth/me` | Current user |
| PUT | `/api/auth/password` | Change password (JSON: current_password, new_password) |
| GET | `/api/tasks` | List tasks. Query: `status`, `priority`, `q`, `overdue`, `today`, `sort`, `limit`, `offset` |
| POST | `/api/tasks` | Create a task (title, description, status, priority, due_date, tags) |
| GET/PATCH/DELETE | `/api/tasks/{id}` | Read, update, delete. Send `"due_date": null` to clear a date |
| GET | `/api/tasks/stats` | Counts by stage, overdue, due today, due this week, completion rate |
| GET | `/api/tasks/tags` | Your tags with counts |
| GET | `/api/tasks/export.csv` | Download all tasks as CSV |
| DELETE | `/api/tasks/completed` | Delete all completed tasks |
| GET | `/health`, `/ready` | Liveness / readiness probes |

Example:

```bash
curl -X POST localhost:8000/api/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"me@example.com","password":"password123"}'
TOKEN=$(curl -s -X POST localhost:8000/api/auth/login -d 'username=me@example.com&password=password123' | python -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -X POST localhost:8000/api/tasks -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"title":"Ship it"}'
```

## Deploy to Kubernetes

1. Push images (CI does this automatically) and replace `YOUR_GITHUB_USER` in `k8s/20-backend.yaml` and `k8s/30-frontend-ingress.yaml`.
2. Edit the secrets in `k8s/00-namespace-secrets.yaml` (or create the Secret separately) and the Ingress host.
3. `kubectl apply -f k8s/`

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

## Upgrading an existing database

Version 1.1 adds `priority`, `due_date`, `tags` and `completed_at` to the `tasks` table. On startup the backend
detects an older table and adds the missing columns, so existing data and Docker volumes keep working.
(`sort` options: `created_desc`, `created_asc`, `due_asc`, `priority_desc`, `title_asc`.)

## Ideas for next steps

Alembic migrations (to replace the automatic column upgrade), refresh tokens, login rate limiting, Prometheus metrics, Helm chart, GitOps with Argo CD.
