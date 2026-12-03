import logging
import os
import shutil
import tempfile
import time
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template_string, request

from src.dedup import DedupEngine
from src.homebox_client import HomeboxClient
from src.vision import extract_metadata

log = logging.getLogger("stash.web")

app = Flask(__name__)
# 50 MB max request body size
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024

HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <title>Stash</title>
  <style>
    :root {
      --bg: #0f172a;
      --card: #1e293b;
      --card-border: #334155;
      --text: #f8fafc;
      --text-muted: #94a3b8;
      --primary: #3b82f6;
      --primary-hover: #2563eb;
      --success: #10b981;
      --danger: #ef4444;
      --radius: 14px;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
      padding: env(safe-area-inset-top, 20px) 16px env(safe-area-inset-bottom, 24px) 16px;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
    }
    .container {
      width: 100%;
      max-width: 500px;
      display: flex;
      flex-direction: column;
      gap: 16px;
    }
    header {
      text-align: center;
      padding: 12px 0 6px 0;
    }
    header h1 {
      font-size: 1.4rem;
      font-weight: 700;
      letter-spacing: -0.02em;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
    }
    header p {
      color: var(--text-muted);
      font-size: 0.85rem;
      margin-top: 4px;
    }
    .card {
      background: var(--card);
      border: 1px solid var(--card-border);
      border-radius: var(--radius);
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 14px;
      box-shadow: 0 4px 20px rgba(0,0,0,0.25);
    }
    .form-group {
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    label {
      font-size: 0.8rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--text-muted);
    }
    select, input[type="text"] {
      width: 100%;
      background: #0f172a;
      border: 1px solid var(--card-border);
      border-radius: 10px;
      color: var(--text);
      font-size: 1rem;
      padding: 12px;
      outline: none;
      -webkit-appearance: none;
      appearance: none;
    }
    select {
      background-image: url("data:image/svg+xml;charset=US-ASCII,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20width%3D%22292.4%22%20height%3D%22292.4%22%3E%3Cpath%20fill%3D%22%2394a3b8%22%20d%3D%22M287%2069.4a17.6%2017.6%200%200%200-13-5.4H18.4c-5%200-9.3%201.8-12.9%205.4A17.6%2017.6%200%200%200%200%2082.2c0%205%201.8%209.3%205.4%2012.9l128%20127.9c3.6%203.6%207.8%205.4%2012.8%205.4s9.2-1.8%2012.8-5.4L287%2095c3.5-3.5%205.4-7.8%205.4-12.8%200-5-1.9-9.2-5.5-12.8z%22%2F%3E%3C%2Fsvg%3E");
      background-repeat: no-repeat;
      background-position: right 14px center;
      background-size: 12px auto;
      padding-right: 36px;
    }
    .segmented {
      display: grid;
      grid-template-columns: 1fr 1fr;
      background: #0f172a;
      padding: 3px;
      border-radius: 10px;
      border: 1px solid var(--card-border);
      gap: 3px;
    }
    .segmented button {
      background: transparent;
      border: none;
      color: var(--text-muted);
      padding: 10px 4px;
      font-size: 0.85rem;
      font-weight: 600;
      border-radius: 8px;
      cursor: pointer;
      transition: all 0.15s ease;
    }
    .segmented button.active {
      background: var(--primary);
      color: #fff;
    }
    .upload-box {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }
    .btn-action {
      background: #0f172a;
      border: 1px dashed var(--card-border);
      border-radius: 10px;
      color: var(--text);
      padding: 16px 8px;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 8px;
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
      text-align: center;
    }
    .btn-action:active {
      background: #1e293b;
    }
    .btn-action svg {
      width: 26px;
      height: 26px;
      stroke: var(--primary);
    }
    .preview-grid {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 8px;
      margin-top: 4px;
    }
    .preview-item {
      position: relative;
      aspect-ratio: 1;
      border-radius: 8px;
      overflow: hidden;
      background: #0f172a;
      border: 1px solid var(--card-border);
    }
    .preview-item img {
      width: 100%;
      height: 100%;
      object-fit: cover;
    }
    .preview-remove {
      position: absolute;
      top: 4px;
      right: 4px;
      background: rgba(0,0,0,0.7);
      color: #fff;
      border: none;
      width: 22px;
      height: 22px;
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 12px;
      cursor: pointer;
    }
    .btn-submit {
      width: 100%;
      background: var(--primary);
      color: #fff;
      border: none;
      border-radius: 12px;
      padding: 15px;
      font-size: 1.05rem;
      font-weight: 700;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      box-shadow: 0 4px 12px rgba(59, 130, 246, 0.35);
      transition: background 0.15s ease;
    }
    .btn-submit:disabled {
      background: #334155;
      color: #64748b;
      box-shadow: none;
      cursor: not-allowed;
    }
    .spinner {
      width: 20px;
      height: 20px;
      border: 3px solid rgba(255,255,255,0.3);
      border-radius: 50%;
      border-top-color: #fff;
      animation: spin 0.8s linear infinite;
      display: none;
    }
    @keyframes spin {
      to { transform: rotate(360deg); }
    }
    .result-card {
      display: none;
      background: #064e3b;
      border: 1px solid #059669;
      border-radius: var(--radius);
      padding: 16px;
      flex-direction: column;
      gap: 10px;
    }
    .result-card h3 {
      font-size: 1.05rem;
      font-weight: 700;
      color: #a7f3d0;
      display: flex;
      align-items: center;
      gap: 6px;
    }
    .result-card p {
      font-size: 0.9rem;
      color: #d1fae5;
      line-height: 1.4;
    }
    .result-link {
      display: inline-block;
      margin-top: 6px;
      background: #10b981;
      color: #064e3b;
      text-decoration: none;
      padding: 10px 14px;
      border-radius: 8px;
      font-weight: 700;
      font-size: 0.9rem;
      text-align: center;
    }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <h1>📦 Stash</h1>
      <p>Instant photo ingestion with local vision AI</p>
    </header>

    <div class="card">
      <!-- Collection selector -->
      <div class="form-group">
        <label for="collectionSelect">Collection</label>
        <select id="collectionSelect" onchange="onCollectionChange()">
          <option value="" disabled selected>Loading collections...</option>
        </select>
      </div>

      <!-- Location selector -->
      <div class="form-group">
        <label for="locationSelect">Location</label>
        <select id="locationSelect">
          <option value="">Default (No Location)</option>
        </select>
      </div>

      <!-- Mode: Multi-photo vs individual -->
      <div class="form-group">
        <label>Photo Grouping Mode</label>
        <div class="segmented">
          <button type="button" id="btnModeMulti" class="active" onclick="setMode('multi')">
            📦 1 Item (Multi-Photo)
          </button>
          <button type="button" id="btnModeSingle" onclick="setMode('single')">
            📑 Separate Items
          </button>
        </div>
      </div>

      <!-- Optional Hint -->
      <div class="form-group">
        <label for="itemHint">Item Name / Hint (Optional)</label>
        <input type="text" id="itemHint" placeholder="e.g. DeWalt driver, vintage chair">
      </div>

      <!-- Image pickers -->
      <div class="form-group">
        <label>Add Photos</label>
        <div class="upload-box">
          <label class="btn-action">
            <svg fill="none" viewBox="0 0 24 24" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="M6.827 6.175A2.31 2.31 0 0 1 5.186 7.23c-.38.054-.757.112-1.134.175C2.999 7.58 2.25 8.507 2.25 9.574V18a2.25 2.25 0 0 0 2.25 2.25h15A2.25 2.25 0 0 0 21.75 18V9.574c0-1.067-.75-1.994-1.802-2.169a47.865 47.865 0 0 0-1.134-.175 2.31 2.31 0 0 1-1.64-1.055l-.822-1.316a2.192 2.192 0 0 0-1.736-1.039 48.774 48.774 0 0 0-5.232 0 2.192 2.192 0 0 0-1.736 1.039l-.821 1.316Z"/><path stroke-linecap="round" stroke-linejoin="round" d="M16.5 12.75a4.5 4.5 0 1 1-9 0 4.5 4.5 0 0 1 9 0ZM18.75 10.5h.008v.008h-.008V10.5Z"/></svg>
            <span>Take Photo</span>
            <input type="file" id="cameraInput" accept="image/*" capture="environment" style="display:none;" onchange="handleFileSelect(event)">
          </label>

          <label class="btn-action">
            <svg fill="none" viewBox="0 0 24 24" stroke-width="2"><path stroke-linecap="round" stroke-linejoin="round" d="m2.25 15.75 5.159-5.159a2.25 2.25 0 0 1 3.182 0l5.159 5.159m-1.5-1.5 1.409-1.409a2.25 2.25 0 0 1 3.182 0l2.909 2.909m-18 3.75h16.5a1.5 1.5 0 0 0 1.5-1.5V6a1.5 1.5 0 0 0-1.5-1.5H3.75A1.5 1.5 0 0 0 2.25 6v12a1.5 1.5 0 0 0 1.5 1.5Zm10.5-11.25h.008v.008h-.008V8.25Zm.375 0a.375.375 0 1 1-.75 0 .375.375 0 0 1 .75 0Z"/></svg>
            <span>Photo Library</span>
            <input type="file" id="libraryInput" accept="image/*" multiple style="display:none;" onchange="handleFileSelect(event)">
          </label>
        </div>

        <div class="preview-grid" id="previewGrid"></div>
      </div>

      <!-- Submit button -->
      <button type="button" class="btn-submit" id="submitBtn" disabled onclick="submitIngest()">
        <span class="spinner" id="spinner"></span>
        <span id="btnText">Select Photos to Ingest</span>
      </button>
    </div>

    <!-- Result display -->
    <div class="result-card" id="resultCard">
      <h3 id="resultTitle">✅ Ingest Successful!</h3>
      <p id="resultDesc"></p>
      <a href="#" target="_blank" class="result-link" id="resultLink">View in Homebox ↗</a>
    </div>
  </div>

  <script>
    let collectionsData = [];
    let selectedFiles = [];
    let currentMode = 'multi'; // 'multi' or 'single'

    async function loadOptions() {
      try {
        const resp = await fetch('/api/options');
        const data = await resp.json();
        collectionsData = data.collections || [];

        const colSelect = document.getElementById('collectionSelect');
        colSelect.innerHTML = '';
        collectionsData.forEach((col, idx) => {
          const opt = document.createElement('option');
          opt.value = col.id;
          opt.textContent = col.name;
          if (idx === 0) opt.selected = true;
          colSelect.appendChild(opt);
        });

        onCollectionChange();
      } catch (err) {
        console.error('Failed to load options:', err);
      }
    }

    function onCollectionChange() {
      const colId = document.getElementById('collectionSelect').value;
      const col = collectionsData.find(c => c.id === colId);
      const locSelect = document.getElementById('locationSelect');

      locSelect.innerHTML = '<option value="">Default (No Location)</option>';
      if (col && col.locations) {
        col.locations.forEach(loc => {
          const opt = document.createElement('option');
          opt.value = loc.id;
          opt.textContent = loc.name;
          locSelect.appendChild(opt);
        });
      }
    }

    function setMode(mode) {
      currentMode = mode;
      document.getElementById('btnModeMulti').classList.toggle('active', mode === 'multi');
      document.getElementById('btnModeSingle').classList.toggle('active', mode === 'single');
    }

    function handleFileSelect(evt) {
      const files = Array.from(evt.target.files);
      selectedFiles = selectedFiles.concat(files);
      renderPreviews();
      evt.target.value = ''; // reset so same file can be picked again
    }

    function removeFile(index) {
      selectedFiles.splice(index, 1);
      renderPreviews();
    }

    function renderPreviews() {
      const grid = document.getElementById('previewGrid');
      grid.innerHTML = '';
      selectedFiles.forEach((file, idx) => {
        const item = document.createElement('div');
        item.className = 'preview-item';

        const img = document.createElement('img');
        img.src = URL.createObjectURL(file);
        item.appendChild(img);

        const btn = document.createElement('button');
        btn.className = 'preview-remove';
        btn.innerHTML = '✕';
        btn.onclick = () => removeFile(idx);
        item.appendChild(btn);

        grid.appendChild(item);
      });

      const submitBtn = document.getElementById('submitBtn');
      const btnText = document.getElementById('btnText');
      if (selectedFiles.length > 0) {
        submitBtn.disabled = false;
        btnText.textContent = `Ingest ${selectedFiles.length} Photo${selectedFiles.length > 1 ? 's' : ''} ✨`;
      } else {
        submitBtn.disabled = true;
        btnText.textContent = 'Select Photos to Ingest';
      }
    }

    async function submitIngest() {
      if (selectedFiles.length === 0) return;

      const submitBtn = document.getElementById('submitBtn');
      const spinner = document.getElementById('spinner');
      const btnText = document.getElementById('btnText');
      const resultCard = document.getElementById('resultCard');

      submitBtn.disabled = true;
      spinner.style.display = 'inline-block';
      btnText.textContent = 'Analyzing with Vision AI...';
      resultCard.style.display = 'none';

      const formData = new FormData();
      selectedFiles.forEach(f => formData.append('files', f));
      formData.append('group_id', document.getElementById('collectionSelect').value);
      formData.append('location_id', document.getElementById('locationSelect').value);
      formData.append('mode', currentMode);
      formData.append('hint', document.getElementById('itemHint').value);

      try {
        const resp = await fetch('/api/upload', {
          method: 'POST',
          body: formData,
        });
        const result = await resp.json();

        if (resp.ok && result.success) {
          resultCard.style.display = 'flex';
          resultCard.style.background = '#064e3b';
          resultCard.style.borderColor = '#059669';
          document.getElementById('resultTitle').textContent = `✅ Created ${result.items.length} Item(s)!`;
          // Names and descriptions come from the vision model: insert as text, never as HTML
          const desc = document.getElementById('resultDesc');
          desc.replaceChildren();
          result.items.forEach((it, i) => {
            if (i > 0) {
              const hr = document.createElement('hr');
              hr.style.cssText = 'margin:8px 0;opacity:0.2';
              desc.appendChild(hr);
            }
            const name = document.createElement('strong');
            name.textContent = it.name || '';
            desc.append(name, document.createElement('br'), document.createTextNode(it.description || ''));
          });
          const firstItem = result.items[0];
          document.getElementById('resultLink').href = firstItem?.url || `/api/item-redirect/${firstItem?.id}`;

          selectedFiles = [];
          renderPreviews();
          document.getElementById('itemHint').value = '';
        } else {
          resultCard.style.display = 'flex';
          resultCard.style.background = '#7f1d1d';
          resultCard.style.borderColor = '#dc2626';
          document.getElementById('resultTitle').textContent = '❌ Ingestion Failed';
          document.getElementById('resultDesc').textContent = result.error || 'Unknown error occurred.';
          document.getElementById('resultLink').style.display = 'none';
        }
      } catch (err) {
        resultCard.style.display = 'flex';
        resultCard.style.background = '#7f1d1d';
        resultCard.style.borderColor = '#dc2626';
        document.getElementById('resultTitle').textContent = '❌ Error';
        document.getElementById('resultDesc').textContent = err.message;
        document.getElementById('resultLink').style.display = 'none';
      } finally {
        submitBtn.disabled = selectedFiles.length === 0;
        spinner.style.display = 'none';
        btnText.textContent = selectedFiles.length > 0 ? `Ingest ${selectedFiles.length} Photos ✨` : 'Select Photos to Ingest';
      }
    }

    loadOptions();
  </script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)


@app.route("/api/options")
def get_options():
    client = app.config["HOMEBOX_CLIENT"]
    collections = client.get_collections_and_locations()
    return jsonify({"collections": collections})


@app.route("/api/item-redirect/<item_id>")
def item_redirect(item_id):
    public_url = os.getenv("HOMEBOX_PUBLIC_URL", "https://homebox.zupke.xyz").rstrip("/")
    return redirect(f"{public_url}/item/{item_id}", code=302)


@app.route("/api/upload", methods=["POST"])
def upload_files():
    files = request.files.getlist("files")
    if not files:
        return jsonify({"success": False, "error": "No files uploaded"}), 400

    group_id = request.form.get("group_id")
    location_id = request.form.get("location_id") or None
    mode = request.form.get("mode", "multi")  # 'multi' or 'single'
    hint = request.form.get("hint", "").strip()

    client: HomeboxClient = app.config["HOMEBOX_CLIENT"]
    dedup: DedupEngine = app.config["DEDUP_ENGINE"]
    ollama_url = app.config["OLLAMA_URL"]
    model = app.config["OLLAMA_MODEL"]

    temp_dir = Path(tempfile.mkdtemp(prefix="hb_upload_"))
    try:
        saved_paths = []
        for idx, f in enumerate(files):
            # Guarantee unique filenames (iOS Safari sends 'image.jpg' for every camera photo)
            orig_ext = Path(f.filename or "").suffix.lower()
            if not orig_ext or orig_ext not in (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"):
                orig_ext = ".jpg"
            safe_name = f"photo_{idx:03d}_{int(time.time() * 1000)}{orig_ext}"
            p = temp_dir / safe_name
            f.save(str(p))
            saved_paths.append(p)

        created_items = []

        if mode == "multi":
            # All photos synthesized into exactly 1 item
            created_items.extend(
                _process_batch(
                    saved_paths, client, dedup, ollama_url, model, group_id, location_id, hint, single_item_mode=True
                )
            )
        else:
            # Each photo is treated as its own independent item
            for img in saved_paths:
                created_items.extend(
                    _process_batch(
                        [img], client, dedup, ollama_url, model, group_id, location_id, hint, single_item_mode=False
                    )
                )

        return jsonify({"success": True, "items": created_items})

    except Exception as exc:
        log.exception("Upload processing failed")
        return jsonify({"success": False, "error": str(exc)}), 500

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _process_batch(
    image_paths: list[Path],
    client: HomeboxClient,
    dedup: DedupEngine,
    ollama_url: str,
    model: str,
    group_id: str | None,
    location_id: str | None,
    hint: str = "",
    single_item_mode: bool = False,
) -> list[dict]:
    meta = extract_metadata([str(p) for p in image_paths], ollama_url, model, single_item_mode=single_item_mode)
    items = meta.get("items", [])
    if not items:
        raise ValueError("AI model did not detect any items in the image(s).")

    public_url = os.getenv("HOMEBOX_PUBLIC_URL", "https://homebox.zupke.xyz").rstrip("/")
    created = []
    for item_data in items:
        if hint and not item_data.get("name"):
            item_data["name"] = hint

        existing = dedup.find_duplicate(item_data, group_id)
        if existing:
            item_id = existing["id"]
            for img in image_paths:
                client.attach_photo(item_id, img, primary=False, target_group_id=group_id)
            created.append({
                "id": item_id,
                "name": existing.get("name"),
                "description": "(Attached photos to existing item)",
                "duplicate": True,
                "url": f"{public_url}/item/{item_id}",
            })
        else:
            created_id = client.create_item(
                item_data,
                target_group_id=group_id,
                target_location_id=location_id,
            )
            for idx, img in enumerate(image_paths):
                client.attach_photo(
                    created_id,
                    img,
                    primary=(idx == 0),
                    target_group_id=group_id,
                )
            created.append({
                "id": created_id,
                "name": item_data.get("name"),
                "description": item_data.get("description"),
                "duplicate": False,
                "url": f"{public_url}/item/{created_id}",
            })

    return created
