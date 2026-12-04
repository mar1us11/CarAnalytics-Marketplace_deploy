import os
import sys
from pathlib import Path

# Ensure backend directory is in sys.path so modules like routers, database, models are found
backend_dir = str(Path(__file__).resolve().parent)
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routers.users import router as users_router
from routers.predictions import router as predictions_router
from routers.recommendations import router as recommendations_router
from routers.listings import router as listings_router
from routers.price_estimate import router as price_estimate_router
from routers.anomaly_risk import router as anomaly_risk_router
from routers.trends import router as trends_router
from routers.saved_searches import router as saved_searches_router
from routers.saved_risk_assessments import router as saved_risk_assessments_router
from routers.favourites import router as favourites_router
from routers.feedback import router as feedback_router
from database import Base, engine, ensure_auth_schema
import models
import threading
from contextlib import asynccontextmanager

Base.metadata.create_all(bind=engine)
ensure_auth_schema(engine)

def _run_eval():
    try:
        import eval
        eval.evaluate_and_update_db("listings_cleaned")
    except ImportError as e:
        print(f"Skipping background scoring (missing dependency): {e}")
    except Exception as e:
        print(f"Background scoring failed and was skipped: {e}")

    try:
        from database import SessionLocal
        from services.trends import sync_all_unprocessed_trends
        with SessionLocal() as db:
            synced = sync_all_unprocessed_trends(db)
            if synced:
                print(f"[TRENDS] Auto-synced {len(synced)} new trend snapshot(s).", flush=True)
    except Exception as e:
        print(f"[TRENDS] Background trends sync skipped: {e}", flush=True)

@asynccontextmanager
async def lifespan(app: FastAPI):
    thread = threading.Thread(target=_run_eval, daemon=True)
    thread.start()
    yield

app = FastAPI(
    title="Car Analytics Marketplace API",
    description="Backend API for the automotive marketplace with intelligent car recommendations",
    version="1.0.0",
    lifespan=lifespan,
)

origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
frontend_origin = os.getenv("FRONTEND_ORIGIN", "").strip().rstrip("/")
if frontend_origin and frontend_origin not in origins:
    origins.append(frontend_origin)

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept", "X-Requested-With"],
)

app.include_router(users_router)
app.include_router(predictions_router)
app.include_router(recommendations_router)
app.include_router(listings_router)
app.include_router(price_estimate_router)
app.include_router(anomaly_risk_router)
app.include_router(trends_router)
app.include_router(saved_searches_router)
app.include_router(saved_risk_assessments_router)
app.include_router(favourites_router)
app.include_router(feedback_router)

@app.get("/")
def root():
    return {
        "message": "Welcome to the Car Analytics Marketplace API! Visit /docs for interactive Swagger UI."
    }

