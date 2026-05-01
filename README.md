# ReceiptBuddy Finance Service

Receipt scanning, expense tracking, inventory management, and invoicing.

## Responsibilities

- Receipt OCR with AI vision parsing (gemma4 via Ollama)
- Expense CRUD with category summaries
- Inventory management with low-stock alerts
- Invoice generation

## API Endpoints

### Receipts
| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/receipts/upload` | Upload receipt image → OCR → structured data |
| GET | `/api/receipts` | List all receipts |
| DELETE | `/api/receipts/{id}` | Delete a receipt |

### Expenses
| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/expenses` | Create expense |
| GET | `/api/expenses` | List expenses (filterable by category) |
| GET | `/api/expenses/summary` | Aggregated expense summary |
| GET | `/api/expenses/{id}` | Get single expense |
| DELETE | `/api/expenses/{id}` | Delete expense |

### Inventory
| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/inventory` | Admin | Create inventory item |
| GET | `/api/inventory` | User | List inventory (filter: `?low_stock=true`) |
| GET | `/api/inventory/alerts/list` | User | Get low-stock alerts |
| GET | `/api/inventory/{id}` | User | Get single item |
| PUT | `/api/inventory/{id}` | Admin | Update item |
| DELETE | `/api/inventory/{id}` | Admin | Delete item |

### Invoices
| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/invoices` | Admin | Create invoice |
| GET | `/api/invoices` | User | List invoices (filter: `?status=`) |
| GET | `/api/invoices/{id}` | User | Get single invoice |

## Tech Stack

- **Framework**: FastAPI (Python 3.12)
- **Database**: PostgreSQL
- **OCR**: Tesseract + gemma4 vision AI via Ollama
- **Storage**: MinIO (S3-compatible) for receipt images

## Quick Start

```bash
docker build -t receiptbuddy-finance .

docker run -p 8002:8002 \
  -e DATABASE_URL=postgresql://user:pass@host:5432/receiptbuddy \
  -e SECRET_KEY=your-secret \
  receiptbuddy-finance
```

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DATABASE_URL` | Yes | — | PostgreSQL connection string |
| `SECRET_KEY` | Yes | — | JWT signing secret |
| `MINIO_ENDPOINT` | No | `localhost:9000` | S3 storage endpoint |
| `MINIO_ACCESS_KEY` | No | `receiptbuddy` | S3 access key |
| `MINIO_SECRET_KEY` | No | `receiptbuddy123` | S3 secret key |
| `OLLAMA_URL` | No | `http://localhost:11434` | LLM for AI receipt parsing |

## Receipt OCR Pipeline

1. Image uploaded → stored in MinIO
2. gemma4 vision AI parses the image directly (most accurate)
3. Fallback: Tesseract OCR + regex extraction
4. Vendor keyword matching for category assignment
5. Result stored in database with confidence score

## Dependencies

- `receiptbuddy-common` — shared library
- PostgreSQL 16+, Redis 7+, MinIO, Ollama (optional, for AI parsing)
