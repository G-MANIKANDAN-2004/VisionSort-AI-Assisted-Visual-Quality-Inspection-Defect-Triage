from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from .config import FRONTEND_BASE_URL, STORAGE_DIR
from .database import Base, engine, SessionLocal
from .models import Product
from .routers import analytics, auth, inspections, products, stations, uploads, users

Base.metadata.create_all(bind=engine)
if "inspection_runs" in inspect(engine).get_table_names():
    if "matching_json" not in {column["name"] for column in inspect(engine).get_columns("inspection_runs")}:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE inspection_runs ADD COLUMN matching_json TEXT NOT NULL DEFAULT '{}'"))
schema_additions = {
    "users": {
        "avatar_path": "VARCHAR(400) NOT NULL DEFAULT ''",
    },
    "inspection_images": {
        "detection_error": "TEXT NOT NULL DEFAULT ''",
    },
    "inspection_runs": {
        "product_name": "VARCHAR(120) NOT NULL DEFAULT ''",
        "material": "VARCHAR(120) NOT NULL DEFAULT ''",
        "characteristics": "TEXT NOT NULL DEFAULT ''",
        "condition": "VARCHAR(20) NOT NULL DEFAULT 'UNCERTAIN'",
    },
    "products": {
        "product_code": "VARCHAR(80)",
        "subcategory": "VARCHAR(80) NOT NULL DEFAULT ''",
        "product_type": "VARCHAR(80) NOT NULL DEFAULT ''",
        "manufacturer": "VARCHAR(120) NOT NULL DEFAULT ''",
        "model_number": "VARCHAR(120) NOT NULL DEFAULT ''",
        "material": "VARCHAR(80) NOT NULL DEFAULT ''",
        "parent_product_id": "INTEGER",
    },
    "reference_images": {
        "image_scope": "VARCHAR(20) NOT NULL DEFAULT 'external'",
        "component_name": "VARCHAR(120) NOT NULL DEFAULT ''",
        "visual_hash": "VARCHAR(16) NOT NULL DEFAULT ''",
        "verified": "BOOLEAN NOT NULL DEFAULT true",
        "auto_generated": "BOOLEAN NOT NULL DEFAULT false",
    },
}
for table, columns in schema_additions.items():
    if table not in inspect(engine).get_table_names():
        continue
    existing_columns = {column["name"] for column in inspect(engine).get_columns(table)}
    with engine.begin() as connection:
        for column, sql_type in columns.items():
            if column not in existing_columns:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))
if "products" in inspect(engine).get_table_names():
    with engine.begin() as connection:
        connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_products_product_code ON products (product_code)"))

(STORAGE_DIR / "avatars").mkdir(parents=True, exist_ok=True)


def seed_products():
    db = SessionLocal()
    try:
        defaults = [
            Product(name="Gear housing", category="Metal / steel", defect_labels="Scratch,Dent,Crack,Corrosion", critical_labels="Crack"),
            Product(name="Control PCB", category="Electronics / PCB", defect_labels="Missing part,Solder bridge,Copper defect", critical_labels="Missing part"),
            Product(name="Bottle cap", category="Plastic products", defect_labels="Moulding mark,Crack,Surface damage"),
            Product(name="Fabric panel", category="Textiles", defect_labels="Tear,Stain,Colour variation,Weaving defect"),
            Product(name="Leaf and stem sample", category="Agriculture & Greenery", defect_labels="Leaf spot,Hole,Discolouration,Stem damage,Disease"),
            Product(name="Wood surface sample", category="Other Materials", defect_labels="Crack,Scratch,Split,Surface damage"),
        ]
        existing = {product.name for product in db.query(Product.name).all()}
        db.add_all([product for product in defaults if product.name not in existing])
        db.commit()
    except IntegrityError:
        db.rollback()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    seed_products()
    yield


app = FastAPI(title="VisionSort API", version="1.0.0", lifespan=lifespan,
              description="Reference image matching and visual quality inspection. Defect detection requires category-specific trained YOLO weights.")
cors_origins = [
    "http://127.0.0.1:5500", "http://localhost:5500",
    "http://127.0.0.1:5173", "http://localhost:5173",
    "http://127.0.0.1:8001", "http://localhost:8001",
    "http://127.0.0.1:8000", "http://localhost:8000",
    "https://visionsort-ai-assisted-visual-quality.onrender.com",
]
for origin in (o.strip().rstrip("/") for o in FRONTEND_BASE_URL.split(",") if o.strip()):
    if origin not in cors_origins:
        cors_origins.append(origin)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_origin_regex=r"https://[a-zA-Z0-9.-]+\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
for r in (auth.router, auth.oauth_router, users.router, products.router, uploads.router, inspections.router, stations.router, stations.monitoring_router, analytics.router):
    app.include_router(r)
app.mount("/files", StaticFiles(directory=STORAGE_DIR), name="files")


@app.get("/api/health")
def health():
    return {"status": "ok"}


frontend = Path(__file__).resolve().parents[2] / "frontend"
if frontend.exists():  # serve the website at /
    app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
