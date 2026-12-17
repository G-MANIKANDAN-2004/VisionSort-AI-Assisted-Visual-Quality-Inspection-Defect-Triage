# VisionSort: AI-Assisted Visual Quality Inspection

A web platform where an inspector uploads a product photo, the backend detects visible defects,
applies product-specific rules to propose a verdict (**PASS / NEEDS_REVIEW / FAIL**), and the
inspector confirms or overrides it. Every image, prediction and human decision is stored.

> **Honest status:** VisionSort requires genuine product reference images and category-specific trained detector weights to provide a complete inspection. Reference views can be registered from Product Management. If weights are missing, inspections return `NEEDS_REVIEW` without fabricated defect boxes. No reference images are generated or seeded by the app.

## Structure
```
visionsort/
├── backend/app/          FastAPI application
│   ├── main.py           app, startup seed, serves /files and the website at /
│   ├── models.py         SQLAlchemy tables: users, products, inspections, predictions, reviews
│   ├── auth.py           PBKDF2 password hashing, JWT, role checks
│   ├── routers/          auth, users, products, inspections, analytics
│   └── services/         preprocess (validate/quality), detector (YOLO or simulated), triage (rules), annotate
├── backend/tests/        pytest: rules, image validation, full API flow
├── frontend/index.html   12-page website (standalone demo, simulated data)
├── training/             YOLO training script + dataset config
├── models/               put <category>.pt weights here (e.g. metal___steel.pt)
├── storage/              uploaded + annotated images (private file storage)
├── Dockerfile, docker-compose.yml (API + PostgreSQL), run.sh, requirements.txt
```

## Run locally (SQLite)

Install the backend packages from the project root:
```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Start the VisionSort backend in one PowerShell window:
```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8001
```

Start the frontend in a second window from the project root:
```powershell
py -m http.server 5500 --directory frontend --bind 127.0.0.1
```

- Frontend: http://127.0.0.1:5500/
- Backend API docs: http://127.0.0.1:8001/docs
- The first account you register becomes admin.
- Authentication integrations need environment settings documented in [AUTH_SETUP.md](AUTH_SETUP.md).

## Run with PostgreSQL (Docker)
```bash
docker compose up --build
```

## API overview
| Method | Path | Purpose | Roles |
|---|---|---|---|
| POST | /api/auth/register, /api/auth/login | create account, get JWT | public |
| GET | /api/auth/me | current user | any |
| GET/POST/PUT/DELETE | /api/products | product profiles, thresholds, critical labels | list: any; edit: admin/supervisor; delete: admin |
| POST | /api/inspections | upload image (multipart: `product_id`, `file`) → detections + verdict | any |
| POST | /api/inspections/quality | brightness/sharpness check | any |
| GET | /api/inspections, /api/inspections/{id} | history | any |
| POST | /api/inspections/{id}/review | inspector confirm/override (stored separately from AI verdict) | any |
| GET | /api/analytics/summary | totals, verdicts, defects by label, pass rate | any |
| GET/PATCH | /api/users... | list users, change role, enable/disable | admin |

Quick test with curl:
```bash
curl -X POST localhost:8001/api/auth/register -H 'Content-Type: application/json' -d '{"name":"Me","email":"me@x.io","password":"VisionPass123"}'
TOKEN=$(curl -s -X POST localhost:8001/api/auth/login -d 'username=me@x.io&password=VisionPass123' | python -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -X POST localhost:8001/api/inspections -H "Authorization: Bearer $TOKEN" -F product_id=1 -F file=@part.jpg
```

## Make detection real (YOLO)
1. Collect and label images for ONE product family (Roboflow / CVAT), export YOLO format into `dataset/` (see `training/data.yaml`).
2. `pip install ultralytics` then `python training/train_yolo.py --category "Metal / steel"`.
3. Weights are saved to `models/metal___steel.pt`; the backend loads them automatically for products in that category.
4. Report precision, recall, mAP and latency (printed by the script) on the held-out test split.

## How the verdict works
`services/triage.py`: detections below the product's confidence threshold are ignored for counting; any
critical label, or ≥ `fail_count` detections → FAIL; any other finding or uncertainty → NEEDS_REVIEW; none → PASS.
PASS means "no supported defect detected", not proof of perfection. A trained inspector makes the final decision.

## Tests
```bash
cd backend && pytest
```

## Known limitations / next steps
- The website in `frontend/` runs on in-browser demo data; connecting its pages to the `/api` endpoints is the next step.
- No database migrations (Alembic), rate limiting or HTTPS config yet; set a strong `SECRET_KEY` before any real deployment.
- Add a model-evaluation report page, batch upload and multi-angle capture.
