# Technical Specification: Local AI Auto-Ingest Service for Homebox

## 1. Overview & Architecture
Build a containerized Python background daemon (`homebox-ai-ingest`) that continuously monitors an input watch directory (or accepts HTTP Webhook/Form POSTs), extracts item metadata from one or multiple images using a local Ollama vision model (`llama3.2-vision` or `minicpm-v`), performs deduplication against an existing Homebox instance, and creates the item via the Homebox REST API with attached photos.

```
[ Input Watch Folder / Webhook ]
               │
               ▼
   [ Ingestion & Batching ]  ──►  Combines 1..N images per item payload
               │
               ▼
     [ Local Ollama API ]    ──►  Multi-image JSON Vision Extraction
               │
               ▼
  [ Homebox Deduplication ]  ──►  Checks GET /api/v1/items?q={serial|name}
               │
        ┌──────┴────────┐
        ▼               ▼
  [ New Item ]    [ Duplicate Match ]
        │               │
        │               ├─► Option A: Skip upload
        │               └─► Option B: Attach new photos to existing item
        ▼
[ Homebox API POST ]        ──►  POST /api/v1/items + POST /api/v1/items/{id}/attachments
```

---

## 2. Environment & Configuration Requirements

Create a `.env` configuration template for deployment:

```env
# Target Homebox Configuration
HOMEBOX_URL=http://homebox:7745
HOMEBOX_API_KEY=hb_token_xxx          # Or use credentials for POST /api/v1/users/login

# Ollama Vision Configuration
OLLAMA_BASE_URL=http://host.docker.internal:11434
OLLAMA_MODEL=llama3.2-vision:latest   # Or minicpm-v

# System Settings
WATCH_DIR=/app/incoming
POLL_INTERVAL_SECONDS=5
DEDUP_MODE=skip                        # Options: 'skip', 'attach_photo', 'overwrite'
LEVENSTHEIN_THRESHOLD=0.85             # For fuzzy name matching
```

---

## 3. Core Functional Requirements & Logic

### Step 1: Batch Image Processing
* Support single images, image groups in subfolders (e.g., `/incoming/item_001/front.jpg`, `/incoming/item_001/label.jpg`), or a multi-part payload.
* Convert input images to `base64` string arrays to send to Ollama.

### Step 2: Vision Model Extraction (Ollama API)
Submit all images for a given item batch to Ollama's `/api/generate` or `/api/chat` endpoint using `format: "json"`.

* **Prompt Requirement:**
  ```text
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
  ```

### Step 3: Deduplication Engine
Before calling Homebox's create endpoint:
1. **Serial Number Search:** If `serialNumber` is present, query `GET /api/v1/items?q={serialNumber}`.
2. **Name & Model Search:** If no serial number exists, query `GET /api/v1/items?q={name}` and run string similarity against `manufacturer + modelNumber` using `difflib.SequenceMatcher`.
3. **Action Routing:**
   * **If Match Found:** Log duplicate match. Based on `DEDUP_MODE`, skip creation or call `POST /api/v1/items/{item_id}/attachments` to attach the new photo to the existing item record.
   * **If No Match:** Proceed to Step 4.

### Step 4: Homebox API Ingestion
1. Authenticate using Bearer Token header: `Authorization: Bearer {HOMEBOX_API_KEY}`.
2. Create Item: Issue `POST /api/v1/items` with payload:
   ```json
   {
     "name": "{manufacturer} {name}",
     "description": "Model: {modelNumber}\nSerial: {serialNumber}\n\n{description}",
     "price": {estimatedValue}
   }
   ```
3. Upload Attachment: Issue `POST /api/v1/items/{created_id}/attachments` with multipart form data (`file=@photo.jpg`, `primary=true`).

---

## 4. Deliverable Files Required from Agent

The repository structure should follow this structure:

```text
homebox-ai-ingest/
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── .env.example
└── src/
    ├── main.py              # Watcher / Scheduler loop
    ├── vision.py            # Ollama API client & prompt parser
    ├── homebox_client.py    # Homebox REST API wrapper (or py-homebox)
    └── dedup.py             # Serial/fuzzy matching module
```

### Reference Implementation Snippet (`src/vision.py`)

```python
import base64
import requests
import json

def extract_metadata(image_paths: list[str], ollama_url: str, model_name: str) -> dict:
    images_b64 = []
    for path in image_paths:
        with open(path, "rb") as f:
            images_b64.append(base64.b64encode(f.read()).decode("utf-8"))

    prompt = (
        "Extract item details from these images. Return strictly JSON with keys: "
        "items (list of objects with name, manufacturer, modelNumber, serialNumber, estimatedValue, description, tags)."
    )

    payload = {
        "model": model_name,
        "prompt": prompt,
        "images": images_b64,
        "stream": False,
        "format": "json"
    }

    resp = requests.post(f"{ollama_url}/api/generate", json=payload)
    resp.raise_for_status()
    return json.loads(resp.json()["response"])
```

### Deployment Docker Compose Component (`docker-compose.yml`)

```yaml
version: '3.8'

services:
  homebox-ai-ingest:
    build: .
    container_name: homebox-ai-ingest
    restart: unless-stopped
    env_file: .env
    volumes:
      - ./incoming:/app/incoming
    extra_hosts:
      - "host.docker.internal:host-gateway"
```

---

## 5. Agent Verification & Acceptance Checklist

Test steps to confirm functional completion:

- [ ] **Single Image Ingest:** Dropping `drill.jpg` into `/incoming` creates a new item in Homebox with correct title, description, and attached photo.
- [ ] **Multi-Image Single Item:** Placing a folder `/incoming/drill_set/` containing `drill_front.jpg` and `serial_plate.jpg` generates 1 item synthesizing serial number and visual features.
- [ ] **Shelf/Multi-Item Ingest:** Uploading a shelf photo creates N individual entries inside Homebox.
- [ ] **Deduplication Check:** Re-submitting an image with an identical serial number flags a duplicate and avoids creating a double entry in Homebox.