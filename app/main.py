"""Finance Service — Receipts, Expenses, Invoices, Inventory."""
import logging
import sys
import traceback
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from common.config import ServiceSettings
from common.database import get_database
from common.models.base import Base
from common.exceptions import ReceiptBuddyException, as_json_response

from services.finance.app.routers import router

settings = ServiceSettings()

logging.basicConfig(level=logging.INFO, stream=sys.stdout)
logger = logging.getLogger("finance-service")


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        db = get_database()
        db.create_all(Base)

        # Migration: convert receipts.date from VARCHAR to DATE if needed
        try:
            engine = db.engine
            with engine.connect() as conn:
                # Check current column type
                result = conn.execute(
                    __import__("sqlalchemy").text(
                        "SELECT data_type FROM information_schema.columns "
                        "WHERE table_name = 'receipts' AND column_name = 'date'"
                    )
                )
                row = result.fetchone()
                if row and row[0].upper() in ("CHARACTER VARYING", "VARCHAR"):
                    logger.info("Migrating receipts.date from VARCHAR to DATE...")
                    # Convert existing DD/MM/YYYY strings to proper dates
                    conn.execute(
                        __import__("sqlalchemy").text(
                            "ALTER TABLE receipts "
                            "ALTER COLUMN date TYPE DATE "
                            "USING CASE "
                            "  WHEN date ~ '^\d{2}/\d{2}/\d{4}$' THEN TO_DATE(date, 'DD/MM/YYYY') "
                            "  WHEN date ~ '^\d{4}-\d{2}-\d{2}$' THEN date::date "
                            "  ELSE NULL "
                            "END"
                        )
                    )
                    conn.commit()
                    logger.info("✅ receipts.date migrated to DATE type")
        except Exception as e:
            logger.warning(f"Migration skipped (non-critical): {e}")

        logger.info("✅ Finance Service: database tables verified")
    except Exception as e:
        logger.error(f"Startup error: {e}")
    yield
    logger.info("👋 Finance Service shutting down")


app = FastAPI(
    title="ReceiptBuddy Finance Service",
    version=settings.VERSION,
    description="Receipt scanning, expense tracking, inventory, invoicing",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api")


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception: {exc}\n{traceback.format_exc()}")
    return JSONResponse(
        status_code=500,
        content={"error": str(exc), "type": type(exc).__name__},
        headers={"Access-Control-Allow-Origin": "*"},
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers={"Access-Control-Allow-Origin": "*"},
    )


@app.exception_handler(ReceiptBuddyException)
async def app_exception_handler(request: Request, exc: ReceiptBuddyException):
    return JSONResponse(
        status_code=exc.status_code,
        content=as_json_response(exc),
        headers={"Access-Control-Allow-Origin": "*"},
    )


@app.get("/health")
def health():
    return {"status": "healthy", "service": "finance", "version": settings.VERSION}
