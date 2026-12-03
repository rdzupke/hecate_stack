import logging
import os
import shutil
import time
from pathlib import Path

from dotenv import load_dotenv

from src.dedup import DedupEngine
from src.homebox_client import HomeboxClient
from src.vision import extract_metadata

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
log = logging.getLogger("stash")

WATCH_DIR = Path(os.getenv("WATCH_DIR", "/app/incoming"))
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL_SECONDS", "5"))
DEDUP_MODE = os.getenv("DEDUP_MODE", "skip")  # skip | attach_photo | overwrite
SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}


# ── Helpers ──────────────────────────────────────────────────────────────────

def move_to(source: Path, destination_dir: Path) -> None:
    """Move a file or directory to destination_dir, avoiding name collisions."""
    destination_dir.mkdir(parents=True, exist_ok=True)
    dest = destination_dir / source.name
    if dest.exists():
        dest = destination_dir / f"{source.stem}_{int(time.time())}{source.suffix}"
    shutil.move(str(source), str(dest))
    log.info("Moved '%s' → %s/", source.name, destination_dir.name)


# ── Core Processing ───────────────────────────────────────────────────────────

def process_batch(
    image_paths: list[Path],
    source: Path,
    client: HomeboxClient,
    dedup: DedupEngine,
    ollama_url: str,
    model: str,
    single_item_mode: bool = False,
) -> None:
    """
    Extract item metadata from a batch of images, deduplicate, and ingest into Homebox.
    On success the source file/folder is moved to processed/.
    On any failure it is moved to failed/ so it won't be retried forever.
    """
    processed_dir = WATCH_DIR / "processed"
    failed_dir = WATCH_DIR / "failed"

    try:
        log.info("Processing %d image(s) from '%s' (single_item_mode=%s)", len(image_paths), source.name, single_item_mode)
        result = extract_metadata([str(p) for p in image_paths], ollama_url, model, single_item_mode=single_item_mode)
        items = result.get("items", [])

        if not items:
            log.warning("No items extracted from '%s' — moving to failed/", source.name)
            move_to(source, failed_dir)
            return

        for item_data in items:
            existing = dedup.find_duplicate(item_data)

            if existing:
                item_name = item_data.get("name", "<unknown>")
                log.info("Duplicate: '%s' matches existing item %s", item_name, existing["id"])

                if DEDUP_MODE == "attach_photo":
                    for img in image_paths:
                        client.attach_photo(existing["id"], img, primary=False)
                        log.info("Attached '%s' to existing item %s", img.name, existing["id"])
                else:
                    log.info("DEDUP_MODE=%s — skipping creation", DEDUP_MODE)

            else:
                created_id = client.create_item(item_data)
                log.info("Created item '%s' (id=%s)", item_data.get("name"), created_id)
                for idx, img in enumerate(image_paths):
                    client.attach_photo(created_id, img, primary=(idx == 0))

        move_to(source, processed_dir)

    except Exception:
        log.exception("Failed to process '%s' — moving to failed/", source.name)
        move_to(source, failed_dir)


# ── Watch Loop ────────────────────────────────────────────────────────────────

def scan(client: HomeboxClient, dedup: DedupEngine, ollama_url: str, model: str) -> None:
    """Single scan pass over WATCH_DIR."""
    skip_dirs = {WATCH_DIR / "processed", WATCH_DIR / "failed"}

    for entry in os.scandir(WATCH_DIR):
        path = Path(entry.path)

        if path in skip_dirs:
            continue

        if entry.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
            # Single image → single-item batch
            process_batch([path], path, client, dedup, ollama_url, model, single_item_mode=False)

        elif entry.is_dir():
            # Subfolder → multi-image batch for one item
            images = sorted(
                p for p in path.iterdir() if p.suffix.lower() in SUPPORTED_EXTENSIONS
            )
            if images:
                process_batch(images, path, client, dedup, ollama_url, model, single_item_mode=True)
            else:
                log.debug("Skipping empty or non-image folder: '%s'", path.name)


import threading
from src.web import app


def run_watcher(client: HomeboxClient, dedup: DedupEngine, ollama_url: str, model: str) -> None:
    log.info(
        "File watcher active. Polling '%s' every %ds",
        WATCH_DIR, POLL_INTERVAL,
    )
    while True:
        try:
            scan(client, dedup, ollama_url, model)
        except Exception:
            log.exception("Unexpected error in scan loop — will retry after %ds", POLL_INTERVAL)
        time.sleep(POLL_INTERVAL)


def main() -> None:
    ollama_url = os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434")
    model = os.getenv("OLLAMA_MODEL", "openbmb/minicpm-v4.7:1b")

    client = HomeboxClient(
        base_url=os.getenv("HOMEBOX_URL", "http://homebox:7745"),
        api_key=os.getenv("HOMEBOX_API_KEY", ""),
        default_location_id=os.getenv("DEFAULT_LOCATION_ID") or None,
        default_label_ids=[
            x.strip()
            for x in (os.getenv("DEFAULT_LABEL_IDS") or "").split(",")
            if x.strip()
        ],
    )
    dedup = DedupEngine(client, threshold=float(os.getenv("LEVENSHTEIN_THRESHOLD", "0.85")))

    # Ensure subdirectories exist on startup
    (WATCH_DIR / "processed").mkdir(parents=True, exist_ok=True)
    (WATCH_DIR / "failed").mkdir(parents=True, exist_ok=True)

    # Configure Flask app
    app.config["HOMEBOX_CLIENT"] = client
    app.config["DEDUP_ENGINE"] = dedup
    app.config["OLLAMA_URL"] = ollama_url
    app.config["OLLAMA_MODEL"] = model

    # Start file watcher in background thread
    watcher_thread = threading.Thread(
        target=run_watcher,
        args=(client, dedup, ollama_url, model),
        daemon=True,
    )
    watcher_thread.start()

    log.info("Starting Web UI on http://0.0.0.0:7746 (model=%s)", model)
    app.run(host="0.0.0.0", port=7746, debug=False)


if __name__ == "__main__":
    main()
