"""Finance routers — receipts, expenses, inventory, invoices."""
import io
from typing import Optional
from fastapi import APIRouter, Depends, UploadFile, File, Form, Query
from sqlalchemy.orm import Session

from common.database import get_db
from common.models import ExpenseCategory
from common.repositories import (
    ReceiptRepository, ExpenseCategoryRepository, ExpenseRepository,
    InventoryRepository, InvoiceRepository, EmployeeRepository,
)
from common.schemas import (
    ReceiptUploadResponse, ReceiptUpdate, ExpenseCreate, ExpenseResponse, ExpenseSummary,
    InventoryItemCreate, InventoryItemUpdate, InventoryItemResponse,
    InvoiceCreate, InvoiceResponse,
)
from common.exceptions import NotFoundException
from common.dependencies import get_current_user, get_admin_user

router = APIRouter(tags=["Finance"])


# ─── EXPENSE CATEGORIES ──────────────────────────────

@router.get("/expense-categories")
def list_categories(db: Session = Depends(get_db)):
    repo = ExpenseCategoryRepository(db)
    return repo.get_active()


# ─── RECEIPTS ────────────────────────────────────────

@router.post("/receipts/upload", response_model=ReceiptUploadResponse)
async def upload_receipt(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """Upload a receipt image, run OCR, and extract data."""
    from services.finance.app.ocr import process_receipt

    image_data = await file.read()
    result = await process_receipt(image_data, file.filename, db)
    return result


@router.get("/receipts")
def list_receipts(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    repo = ReceiptRepository(db)
    return repo.list(skip=skip, limit=limit, order_by="created_at", descending=True)


@router.delete("/receipts/{receipt_id}")
def delete_receipt(
    receipt_id: int,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    repo = ReceiptRepository(db)
    repo.delete(receipt_id)
    return {"message": "Receipt deleted"}


@router.put("/receipts/{receipt_id}")
def update_receipt(
    receipt_id: int,
    req: ReceiptUpdate,
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """Update receipt fields (vendor, total, date, category, line_items)."""
    repo = ReceiptRepository(db)
    updated = repo.update_from_schema(receipt_id, req)
    return {
        "receipt_id": updated.id,
        "vendor": updated.vendor,
        "total": updated.total,
        "category": updated.category,
        "date": updated.date.isoformat() if updated.date else None,
        "image_url": updated.image_url,
        "line_items": updated.line_items or [],
    }


# ─── EXPENSES ────────────────────────────────────────

@router.post("/expenses", response_model=ExpenseResponse, status_code=201)
def create_expense(req: ExpenseCreate, db: Session = Depends(get_db), _=Depends(get_current_user)):
    repo = ExpenseRepository(db)
    return repo.create_from_schema(req)


@router.get("/expenses", response_model=list[ExpenseResponse])
def list_expenses(
    skip: int = 0,
    limit: int = 100,
    category: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    repo = ExpenseRepository(db)
    if category:
        return repo.list(skip=skip, limit=limit, category=category, order_by="date", descending=True)
    return repo.list(skip=skip, limit=limit, order_by="date", descending=True)


@router.get("/expenses/summary", response_model=ExpenseSummary)
def expense_summary(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    repo = ExpenseRepository(db)
    return repo.get_summary(start_date or "", end_date or "")


@router.get("/expenses/{expense_id}", response_model=ExpenseResponse)
def get_expense(expense_id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    repo = ExpenseRepository(db)
    return repo.get_or_404(expense_id)


@router.delete("/expenses/{expense_id}")
def delete_expense(expense_id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    repo = ExpenseRepository(db)
    repo.delete(expense_id)
    return {"message": "Expense deleted"}


# ─── INVENTORY ───────────────────────────────────────

@router.post("/inventory", response_model=InventoryItemResponse, status_code=201)
def create_inventory_item(
    req: InventoryItemCreate,
    db: Session = Depends(get_db),
    _=Depends(get_admin_user),
):
    repo = InventoryRepository(db)
    return repo.create_from_schema(req)


@router.get("/inventory", response_model=list[InventoryItemResponse])
def list_inventory(
    skip: int = 0,
    limit: int = 100,
    low_stock: bool = Query(False),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    repo = InventoryRepository(db)
    if low_stock:
        return repo.get_low_stock()
    return repo.list(skip=skip, limit=limit)


@router.get("/inventory/alerts/list")
def inventory_alerts(
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    """Get low stock alerts."""
    repo = InventoryRepository(db)
    items = repo.get_low_stock()
    return [
        {
            "id": item.id,
            "name": item.name,
            "quantity": item.quantity,
            "min_stock": item.min_stock,
            "unit_price": item.unit_price,
        }
        for item in items
    ]


@router.get("/inventory/{item_id}", response_model=InventoryItemResponse)
def get_inventory_item(item_id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    repo = InventoryRepository(db)
    return repo.get_or_404(item_id)


@router.put("/inventory/{item_id}", response_model=InventoryItemResponse)
def update_inventory_item(
    item_id: int,
    req: InventoryItemUpdate,
    db: Session = Depends(get_db),
    _=Depends(get_admin_user),
):
    repo = InventoryRepository(db)
    return repo.update_from_schema(item_id, req)


@router.delete("/inventory/{item_id}")
def delete_inventory_item(
    item_id: int,
    db: Session = Depends(get_db),
    _=Depends(get_admin_user),
):
    repo = InventoryRepository(db)
    repo.delete(item_id)
    return {"message": "Item deleted"}


# ─── INVOICES ────────────────────────────────────────

@router.post("/invoices", response_model=InvoiceResponse, status_code=201)
def create_invoice(
    req: InvoiceCreate,
    db: Session = Depends(get_db),
    _=Depends(get_admin_user),
):
    repo = InvoiceRepository(db)
    import random
    invoice_number = f"INV-{random.randint(10000, 99999)}"
    return repo.create(invoice_number=invoice_number, **req.model_dump())


@router.get("/invoices", response_model=list[InvoiceResponse])
def list_invoices(
    skip: int = 0,
    limit: int = 100,
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    _=Depends(get_current_user),
):
    repo = InvoiceRepository(db)
    if status:
        return repo.get_by_status(status)
    return repo.list(skip=skip, limit=limit, order_by="created_at", descending=True)


@router.get("/invoices/{invoice_id}", response_model=InvoiceResponse)
def get_invoice(invoice_id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    repo = InvoiceRepository(db)
    return repo.get_or_404(invoice_id)
