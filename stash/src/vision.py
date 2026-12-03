import base64
import io
import json
import logging

import requests
from PIL import Image
import pillow_heif

# Register HEIF/HEIC opener with Pillow once at import time
pillow_heif.register_heif_opener()

log = logging.getLogger(__name__)

_CONVERT_EXTENSIONS = {".heic", ".heif"}


def _to_jpeg_bytes(path: str) -> bytes:
    """Convert any image (including HEIC) to JPEG bytes for Ollama compatibility."""
    ext = path.rsplit(".", 1)[-1].lower()
    if f".{ext}" in _CONVERT_EXTENSIONS:
        log.debug("Converting HEIC/HEIF → JPEG: %s", path)
    with Image.open(path) as img:
        # Ensure RGB (drop alpha channel if present, e.g. RGBA PNG)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        return buf.getvalue()

PROMPT_SHELF = """\
You are an expert home inventory manager. Analyze the provided image(s) of physical items.
Extract the following structured JSON attributes:
{
  "items": [
    {
      "name": "Short descriptive title",
      "manufacturer": "Brand/Maker",
      "modelNumber": "Model string or null",
      "serialNumber": "Unique serial number or null",
      "estimatedValue": 0.00,
      "description": "1-2 sentence summary of item condition and features",
      "tags": ["tag1", "tag2"]
    }
  ]
}
If multiple distinct items exist on a shelf/grid, return each item separately inside the "items" array.
Return strictly valid JSON only — no prose, no markdown, no code fences.\
"""

PROMPT_SINGLE_ITEM = """\
You are an expert home inventory manager. The provided image(s) show ONE SINGLE physical item from different angles or close-up views (e.g. front view, back view, serial number/model label, packaging).
Synthesize all the images into EXACTLY ONE item record.
Extract the following structured JSON attributes:
{
  "items": [
    {
      "name": "Short descriptive title of the whole item/set",
      "manufacturer": "Brand/Maker",
      "modelNumber": "Model string or null",
      "serialNumber": "Unique serial number or null",
      "estimatedValue": 0.00,
      "description": "1-2 sentence summary of item condition, features, and components",
      "tags": ["tag1", "tag2"]
    }
  ]
}
IMPORTANT: Return exactly ONE object inside the "items" array representing the item shown. Do NOT create separate entries for different photos or parts.
Return strictly valid JSON only — no prose, no markdown, no code fences.\
"""


def extract_metadata(
    image_paths: list[str],
    ollama_url: str,
    model_name: str,
    single_item_mode: bool = False,
) -> dict:
    """Send images to a local Ollama vision model and return structured item metadata."""
    images_b64 = []
    for path in image_paths:
        jpeg_bytes = _to_jpeg_bytes(path)
        images_b64.append(base64.b64encode(jpeg_bytes).decode("utf-8"))

    prompt = PROMPT_SINGLE_ITEM if single_item_mode else PROMPT_SHELF

    payload = {
        "model": model_name,
        "prompt": prompt,
        "images": images_b64,
        "stream": False,
        "format": "json",
    }

    log.debug(
        "Sending %d image(s) to Ollama model '%s' (single_item_mode=%s)",
        len(images_b64), model_name, single_item_mode,
    )
    resp = requests.post(f"{ollama_url}/api/generate", json=payload, timeout=120)
    if not resp.ok:
        log.error("Ollama %s error — body: %.500s", resp.status_code, resp.text)
    resp.raise_for_status()

    raw = resp.json().get("response", "").strip()
    # Strip thinking tags if present
    import re
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    # Strip markdown code blocks if model wrapped the JSON
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        data = json.loads(raw)
        items = data.get("items", [])
        if single_item_mode and len(items) > 1:
            # Consolidate into single primary item
            primary = items[0]
            for extra in items[1:]:
                if not primary.get("serialNumber") and extra.get("serialNumber"):
                    primary["serialNumber"] = extra["serialNumber"]
                if not primary.get("modelNumber") and extra.get("modelNumber"):
                    primary["modelNumber"] = extra["modelNumber"]
                if extra.get("description") and extra["description"] not in primary.get("description", ""):
                    primary["description"] = f"{primary.get('description', '')} {extra['description']}".strip()
            data["items"] = [primary]
        return data
    except json.JSONDecodeError as exc:
        log.error("Ollama returned non-JSON response: %.200s", raw)
        raise ValueError(f"Could not parse Ollama response as JSON: {exc}") from exc
