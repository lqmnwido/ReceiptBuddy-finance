"""Receipt OCR processing — stores image, uses AI vision for extraction."""
import re
import json
import base64
import logging
from datetime import datetime, date
from typing import Optional

from common.repositories import ReceiptRepository
from common.schemas import ReceiptUploadResponse
from common.services.storage import get_storage

logger = logging.getLogger(__name__)


async def _try_ollama_vision(image_data: bytes) -> Optional[dict]:
    """Send receipt image directly to gemma4 vision model for extraction."""
    try:
        import httpx
        from common.config import ServiceSettings

        settings = ServiceSettings()
        ollama_url = getattr(settings, "OLLAMA_URL", "http://host.docker.internal:11434")
        model = getattr(settings, "LLM_MODEL", "gemma4:e4b")

        # Encode image as base64
        img_b64 = base64.b64encode(image_data).decode()

        logger.info(f"Sending receipt image to {model} vision at {ollama_url}")

        async with httpx.AsyncClient(timeout=180) as client:
            resp = await client.post(
                f"{ollama_url}/api/chat",
                json={
                    "model": model,
                    "stream": False,
                    "messages": [
                        {
                            "role": "user",
                            "content": "Extract the receipt data from this image. Return ONLY valid JSON with fields: vendor (string), total (number), date (string), category (string), line_items (array of {description, price}). Use null for unknown fields. No markdown, no explanation.",
                            "images": [img_b64],
                        },
                    ],
                },
            )

            if resp.status_code != 200:
                logger.error(f"Ollama vision returned {resp.status_code}: {resp.text[:200]}")
                return None

            result = resp.json()
            text = result.get("message", {}).get("content", "")
            logger.info(f"Vision response length={len(text)}")

            # Try to extract JSON from response
            json_match = re.search(r'\{.*\}', text, re.DOTALL)
            if not json_match:
                logger.warning(f"No JSON found in vision response: {text[:200]}")
                return None

            data = json.loads(json_match.group())
            if data.get("total"):
                data["total"] = float(data["total"])
            logger.info(f"Vision parsed: vendor={data.get('vendor')}, total={data.get('total')}, date={data.get('date')}")
            return data

    except Exception as e:
        logger.error(f"Ollama vision failed: {e}", exc_info=True)
        return None


def _extract_total(text: str) -> Optional[float]:
    """Extract total amount from OCR text using multiple patterns."""
    lines = text.strip().split("\n")
    patterns = [
        re.compile(r'(?:total|amount|due|sum)[:\s]*rm\s*(\d+\.?\d{0,2})', re.IGNORECASE),
        re.compile(r'(?:total|amount|due|sum)[:\s]*\$?(\d+\.\d{2})', re.IGNORECASE),
        re.compile(r'(?:total|amount|due|sum)[:\s]*\$?(\d+)', re.IGNORECASE),
    ]
    for pattern in patterns:
        for line in lines:
            match = pattern.search(line)
            if match:
                try:
                    return float(match.group(1))
                except ValueError:
                    pass
    for line in lines:
        if re.search(r'total', line, re.IGNORECASE):
            nums = re.findall(r'(\d+\.?\d*)', line)
            if nums:
                try:
                    val = float(nums[-1])
                    if val > 0:
                        return val
                except ValueError:
                    pass
    curr_patterns = [
        re.compile(r'rm\s*(\d+\.?\d{0,2})', re.IGNORECASE),
        re.compile(r'\$(\d+\.\d{2})'),
    ]
    for pattern in curr_patterns:
        for line in lines:
            matches = pattern.findall(line)
            if matches:
                try:
                    return float(matches[-1])
                except ValueError:
                    pass
    return None


def _parse_date(date_str: str) -> Optional[date]:
    """Parse a date string in DD/MM/YYYY or YYYY-MM-DD format to a date object."""
    if not date_str:
        return None
    date_str = date_str.strip().replace("-", "/")
    # Try DD/MM/YYYY first
    match = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{4})$', date_str)
    if match:
        try:
            return date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        except ValueError:
            pass
    # Try YYYY/MM/DD
    match = re.match(r'^(\d{4})/(\d{1,2})/(\d{1,2})$', date_str)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            pass
    return None


def _extract_date(text: str) -> Optional[date]:
    lines = text.strip().split("\n")
    patterns = [
        re.compile(r'(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})'),
        re.compile(r'(\d{4}[/-]\d{1,2}[/-]\d{1,2})'),
    ]
    for pattern in patterns:
        for line in lines:
            match = pattern.search(line)
            if match:
                parsed = _parse_date(match.group(1))
                if parsed:
                    return parsed
    return None


def _extract_vendor(text: str) -> Optional[str]:
    lines = [l.strip() for l in text.strip().split("\n") if l.strip()]
    if not lines:
        return None
    skip_words = ["tax", "invoice", "receipt", "sst", "bill", "tel:", "email", "www"]
    for line in lines:
        line_lower = line.lower()
        if any(line_lower.startswith(w) for w in skip_words):
            continue
        if len(line) > 3 and len(line) <= 255:
            return line[:255]
    return lines[0][:255]


def _extract_line_items(text: str) -> list:
    lines = [l.strip() for l in text.strip().split("\n") if l.strip()]
    items = []
    patterns = [
        re.compile(r'(.+?)\s+\$?(\d+\.\d{2})$'),
        re.compile(r'(.+?)\s+rm\s*(\d+\.\d{2})$', re.IGNORECASE),
        re.compile(r'(.+?)\s+(\d+\.\d{2})\s*$'),
    ]
    for line in lines:
        for pattern in patterns:
            match = pattern.match(line)
            if match:
                desc = match.group(1).strip()
                price = float(match.group(2))
                if not any(w in desc.lower() for w in ["total", "subtotal", "tax", "change", "cash"]):
                    items.append({"description": desc, "price": price})
                break
    return items


async def process_receipt(image_data: bytes, filename: str, db=None):
    """Process a receipt image: store in MinIO, run OCR, parse with AI.

    Pipeline:
    1. Store image in MinIO
    2. Try gemma4 vision AI for direct image parsing (most accurate)
    3. Fallback: Tesseract OCR + regex extraction
    4. Store receipt record in DB
    """
    storage = get_storage()
    image_url = storage.upload_file(image_data, filename)

    raw_text = ""
    vendor = None
    total = None
    receipt_date = None
    line_items = []
    confidence = 0.0

    # Step 1: Try gemma4 vision AI (direct image parsing — most accurate)
    vision_data = await _try_ollama_vision(image_data)
    if vision_data:
        vendor = vision_data.get("vendor") or vendor
        total = vision_data.get("total") or total
        # Parse date from vision response (returns DD/MM/YYYY string)
        vision_date_str = vision_data.get("date")
        if vision_date_str:
            parsed = _parse_date(vision_date_str)
            if parsed:
                receipt_date = parsed
        if vision_data.get("line_items"):
            line_items = vision_data["line_items"]
        confidence = 0.95
        logger.info(f"Vision AI success: vendor={vendor}, total={total}, date={receipt_date}")

    # Step 2: Fallback to Tesseract OCR + regex
    if not total or not vendor:
        try:
            import pytesseract
            from PIL import Image
            import io as _io

            img = Image.open(_io.BytesIO(image_data))
            raw_text = pytesseract.image_to_string(img)

            if confidence < 0.9:  # Only use OCR regex if vision didn't give full data
                if not total:
                    total = _extract_total(raw_text)
                if not receipt_date:
                    receipt_date = _extract_date(raw_text)
                if not vendor:
                    vendor = _extract_vendor(raw_text)
                if not line_items:
                    line_items = _extract_line_items(raw_text)
                confidence = max(confidence, 0.7)

        except Exception:
            pass

    # Step 3: Determine category
    category = None
    vendor_lower = (vendor or "").lower()
    if any(w in vendor_lower for w in ["restaurant", "cafe", "food", "pizza", "coffee", "sunset", "bistro"]):
        category = "Food & Dining"
    elif any(w in vendor_lower for w in ["gas", "fuel", "uber", "lyft", "taxi"]):
        category = "Transportation"
    elif any(w in vendor_lower for w in ["walmart", "target", "office", "staples"]):
        category = "Office Supplies"
    else:
        category = "Other"

    # Step 4: Store receipt in database
    repo = ReceiptRepository(db)
    receipt = repo.create(
        filename=filename,
        image_url=image_url,
        vendor=vendor,
        total=total,
        date=receipt_date,
        category=category,
        raw_text=raw_text,
        line_items=line_items,
        confidence=confidence,
    )

    # Step 5: Auto-create expense from receipt data
    if total and total > 0:
        try:
            from common.repositories import ExpenseRepository
            from common.schemas import ExpenseCreate
            expense_repo = ExpenseRepository(db)
            today = receipt_date.isoformat() if receipt_date else datetime.utcnow().strftime("%Y-%m-%d")
            expense_repo.create(
                receipt_id=receipt.id,
                category=category or "Other",
                amount=total,
                description=f"Receipt from {vendor or 'unknown'} ({receipt_date or 'unknown date'})",
                date=today,
                is_recurring=False,
            )
            logger.info(f"Auto-created expense for receipt {receipt.id}: RM {total}")
        except Exception as e:
            logger.error(f"Failed to auto-create expense: {e}")

    return ReceiptUploadResponse(
        receipt_id=receipt.id,
        vendor=receipt.vendor,
        total=receipt.total,
        category=receipt.category,
        date=receipt.date,
        confidence=receipt.confidence,
        image_url=receipt.image_url,
        line_items=receipt.line_items or [],
    )
