import os
import uuid
from fastapi import FastAPI, UploadFile, File, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text, inspect
from db import engine, get_db
from models import Base, User
from auth import hash_password

from routes.auth_routes import router as auth_router
from routes.meters import router as meters_router
from routes.containers import router as containers_router
from routes.trucks import router as trucks_router
from routes.assignments import router as assignments_router
from routes.events import router as events_router
from routes.alerts_routes import router as alerts_router
from routes.users import router as users_router
from routes.dashboard import router as dashboard_router
from routes.locations import router as locations_router
from routes.trips import router as trips_router
from routes.meter_boxes import router as meter_boxes_router
from routes.container_seals import router as container_seals_router


def run_migrations():
    """Auto-add missing columns to existing tables for v2 -> v3 upgrade on PostgreSQL."""
    dialect = engine.dialect.name
    if dialect != "postgresql":
        return
    inspector = inspect(engine)
    existing_tables = inspector.get_table_names()
    type_map = {
        "VARCHAR": lambda c: f"VARCHAR({c.type.length})" if hasattr(c.type, 'length') and c.type.length else "VARCHAR(255)",
        "String": lambda c: f"VARCHAR({c.type.length})" if hasattr(c.type, 'length') and c.type.length else "VARCHAR(255)",
        "Text": lambda c: "TEXT",
        "TEXT": lambda c: "TEXT",
        "Float": lambda c: "DOUBLE PRECISION",
        "FLOAT": lambda c: "DOUBLE PRECISION",
        "Integer": lambda c: "INTEGER",
        "INTEGER": lambda c: "INTEGER",
        "Boolean": lambda c: "BOOLEAN",
        "BOOLEAN": lambda c: "BOOLEAN",
        "DateTime": lambda c: "TIMESTAMP",
        "DATETIME": lambda c: "TIMESTAMP",
        "JSON": lambda c: "JSON",
    }
    with engine.begin() as conn:
        for table_obj in Base.metadata.sorted_tables:
            if table_obj.name not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table_obj.name)}
            for col in table_obj.columns:
                if col.name in existing_cols:
                    continue
                col_type_name = type(col.type).__name__
                type_fn = type_map.get(col_type_name)
                if type_fn:
                    sql_type = type_fn(col)
                else:
                    sql_type = "TEXT"
                conn.execute(text(f'ALTER TABLE {table_obj.name} ADD COLUMN {col.name} {sql_type}'))


run_migrations()
Base.metadata.create_all(bind=engine)

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = FastAPI(
    title="TraceChain API",
    description="Asset tracking system for smart meters with cryptographic QR, chain of custody, and real-time alerts",
    version="3.0.0"
)

cors_origins = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:5173,http://localhost:5174,http://localhost:5175,https://localhost:5175"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins + ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

app.include_router(auth_router, prefix="/api/auth", tags=["Authentication"])
app.include_router(dashboard_router, prefix="/api/dashboard", tags=["Dashboard"])
app.include_router(meters_router, prefix="/api/meters", tags=["Meters"])
app.include_router(containers_router, prefix="/api/containers", tags=["Containers"])
app.include_router(trucks_router, prefix="/api/trucks", tags=["Trucks"])
app.include_router(locations_router, prefix="/api/locations", tags=["Locations"])
app.include_router(trips_router, prefix="/api/trips", tags=["Trips"])
app.include_router(assignments_router, prefix="/api/assignments", tags=["Assignments"])
app.include_router(events_router, prefix="/api/events", tags=["Events"])
app.include_router(alerts_router, prefix="/api/alerts", tags=["Alerts"])
app.include_router(users_router, prefix="/api/users", tags=["Users"])
app.include_router(meter_boxes_router, prefix="/api", tags=["Meter Boxes"])
app.include_router(container_seals_router, prefix="/api", tags=["Container Seals"])


@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)):
    allowed_types = ["image/jpeg", "image/png", "image/webp", "image/gif"]
    if file.content_type not in allowed_types:
        raise HTTPException(status_code=400, detail="Invalid file type. Only images allowed.")
    
    ext = file.filename.split(".")[-1] if "." in file.filename else "jpg"
    unique_filename = f"{uuid.uuid4()}.{ext}"
    file_path = os.path.join(UPLOAD_DIR, unique_filename)
    
    contents = await file.read()
    with open(file_path, "wb") as f:
        f.write(contents)
    
    return {
        "filename": unique_filename,
        "url": f"/uploads/{unique_filename}"
    }


@app.get("/")
def root():
    return {"status": "ok", "service": "TraceChain API", "version": "3.0.0"}


@app.get("/health")
def health():
    return {"status": "ok", "service": "tracechain-api", "version": "3.0.0"}


@app.post("/api/seed")
def run_seed():
    try:
        from seed import seed_database
        seed_database()
        return {"status": "seeded"}
    except Exception as e:
        import traceback
        return {"status": "error", "detail": str(e), "trace": traceback.format_exc()}


@app.post("/api/reseed")
def run_reseed():
    try:
        from db import SessionLocal
        db = SessionLocal()
        # Delete all data in reverse-dependency order
        for table in reversed(Base.metadata.sorted_tables):
            db.execute(table.delete())
        db.commit()
        db.close()
        from seed import seed_database
        seed_database()
        return {"status": "reseeded"}
    except Exception as e:
        import traceback
        return {"status": "error", "detail": str(e), "trace": traceback.format_exc()}


@app.on_event("startup")
def create_default_admin():
    from sqlalchemy.orm import Session
    from db import SessionLocal
    
    db = SessionLocal()
    try:
        user_count = db.query(User).count()
        if user_count == 0:
            admin = User(
                username="admin",
                password_hash=hash_password("admin123"),
                role="super_admin"
            )
            db.add(admin)
            db.commit()
    finally:
        db.close()
