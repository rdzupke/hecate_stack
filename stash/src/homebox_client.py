import logging
import os
import sqlite3
from pathlib import Path

import requests

log = logging.getLogger(__name__)

# MIME types by extension for the multipart upload
_MIME_MAP = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".heic": "image/heic",
    ".heif": "image/heif",
}

DB_PATH = Path(os.getenv("HOMEBOX_DB_PATH", "/homebox-data/homebox.db"))


class HomeboxClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        default_location_id: str | None = None,
        default_label_ids: list[str] | None = None,
        db_path: Path = DB_PATH,
    ):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {api_key}"})
        self.default_location_id = default_location_id
        self.default_label_ids = default_label_ids or []
        self.db_path = db_path
        self._default_group_id = None

    def get_default_group_id(self) -> str:
        """Get the active group ID for the API user."""
        if self._default_group_id:
            return self._default_group_id
        try:
            r = self.session.get(f"{self.base_url}/api/v1/users/self", timeout=10)
            if r.ok:
                self._default_group_id = r.json().get("item", {}).get("defaultGroupId")
                return self._default_group_id
        except Exception:
            pass
        return ""

    @staticmethod
    def _tenant_headers(group_id: str | None) -> dict:
        """Scope a request to a collection. Without this Homebox uses the user's default."""
        return {"X-Tenant": group_id} if group_id else {}

    def get_collections_and_locations(self) -> list[dict]:
        """Return list of collections, each with their associated locations."""
        collections = []
        if not self.db_path.exists():
            # Fallback to API if DB is not mounted
            try:
                r = self.session.get(f"{self.base_url}/api/v1/groups/all", timeout=10)
                if r.ok:
                    for g in r.json():
                        collections.append({"id": g["id"], "name": g["name"], "locations": []})
            except Exception:
                log.exception("Error fetching collections via API")
            return collections

        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()

            # Fetch groups
            groups_rows = cur.execute("SELECT id, name FROM groups ORDER BY name").fetchall()
            group_map = {}
            for g in groups_rows:
                g_dict = {"id": g["id"], "name": g["name"], "locations": []}
                group_map[g["id"]] = g_dict
                collections.append(g_dict)

            # Fetch locations for groups
            loc_rows = cur.execute("""
                SELECT e.id, e.name, e.group_entities
                FROM entities e
                JOIN entity_types et ON e.entity_type_entities = et.id
                WHERE et.is_location = 1
                ORDER BY e.name
            """).fetchall()

            for loc in loc_rows:
                gid = loc["group_entities"]
                if gid in group_map:
                    group_map[gid]["locations"].append({
                        "id": loc["id"],
                        "name": loc["name"],
                    })

            conn.close()
        except Exception:
            log.exception("Error querying collections and locations from SQLite")

        return collections

    def search_items(self, query: str, group_id: str | None = None) -> list[dict]:
        """Search Homebox items by query string. Returns a list of item dicts."""
        resp = self.session.get(
            f"{self.base_url}/api/v1/entities",
            params={"q": query},
            headers=self._tenant_headers(group_id),
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json().get("items", [])

    def get_item(self, item_id: str, group_id: str | None = None) -> dict:
        """Fetch one item's full record (search results omit fields such as serialNumber)."""
        resp = self.session.get(
            f"{self.base_url}/api/v1/entities/{item_id}",
            headers=self._tenant_headers(group_id),
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def create_item(
        self,
        item_data: dict,
        target_group_id: str | None = None,
        target_location_id: str | None = None,
    ) -> str:
        """Create a new Homebox item from AI-extracted metadata. Returns the new item ID."""
        manufacturer = (item_data.get("manufacturer") or "").strip()
        name = (item_data.get("name") or "").strip()
        if not name:
            name = "Unnamed Item"
        full_name = f"{manufacturer} {name}".strip() if manufacturer and manufacturer.lower() not in name.lower() else name

        description_lines = []
        if item_data.get("modelNumber"):
            description_lines.append(f"Model: {item_data['modelNumber']}")
        if item_data.get("serialNumber") and str(item_data.get("serialNumber")).lower() != "null":
            description_lines.append(f"Serial: {item_data['serialNumber']}")
        if item_data.get("estimatedValue"):
            description_lines.append(f"Estimated Value: ${item_data['estimatedValue']}")
        if item_data.get("description"):
            description_lines.append(f"\n{item_data['description']}")

        payload: dict = {
            "name": full_name,
            "description": "\n".join(description_lines),
            "quantity": 1,
        }

        if manufacturer:
            payload["manufacturer"] = manufacturer
        if item_data.get("modelNumber"):
            payload["modelNumber"] = str(item_data["modelNumber"])

        # The configured default location and tags belong to the user's default
        # collection, and Homebox rejects them in any other one.
        in_default_group = not target_group_id or target_group_id == self.get_default_group_id()

        loc_id = target_location_id or (self.default_location_id if in_default_group else None)
        if loc_id:
            payload["parentId"] = loc_id
        if self.default_label_ids and in_default_group:
            payload["tagIds"] = self.default_label_ids

        resp = self.session.post(
            f"{self.base_url}/api/v1/entities",
            json=payload,
            headers=self._tenant_headers(target_group_id),
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()["id"]

    def attach_photo(
        self,
        item_id: str,
        image_path: Path,
        primary: bool = False,
        target_group_id: str | None = None,
    ) -> None:
        """Upload a photo to an existing Homebox entity."""
        mime = _MIME_MAP.get(image_path.suffix.lower(), "image/jpeg")
        with open(image_path, "rb") as fh:
            resp = self.session.post(
                f"{self.base_url}/api/v1/entities/{item_id}/attachments",
                files={"file": (image_path.name, fh, mime)},
                data={
                    "name": image_path.name,
                    "type": "photo",
                    "primary": "true" if primary else "false",
                },
                headers=self._tenant_headers(target_group_id),
                timeout=60,
            )
        resp.raise_for_status()

        log.debug("Attached '%s' to item %s (primary=%s)", image_path.name, item_id, primary)
