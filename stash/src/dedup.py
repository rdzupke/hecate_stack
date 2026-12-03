import difflib
import logging

log = logging.getLogger(__name__)


class DedupEngine:
    def __init__(self, client, threshold: float = 0.85):
        self.client = client
        self.threshold = threshold

    def _has_serial(self, item: dict, serial: str, group_id: str | None) -> bool:
        """True if the item carries exactly this serial (lower-cased), not merely a search hit."""
        # Items created by Stash record the serial as a line in the description
        lines = (item.get("description") or "").splitlines()
        if any(line.strip().lower() == f"serial: {serial}" for line in lines):
            return True
        detail = self.client.get_item(item["id"], group_id)
        return str(detail.get("serialNumber") or "").strip().lower() == serial

    def find_duplicate(self, item_data: dict, group_id: str | None = None) -> dict | None:
        """Return an existing Homebox item if a duplicate is detected, else None."""
        serial = item_data.get("serialNumber")
        name = item_data.get("name", "")
        manufacturer = item_data.get("manufacturer", "")
        model_number = item_data.get("modelNumber", "")

        # Clean serial number: ignore null/none/unknown placeholders
        if serial and str(serial).strip().lower() in ("none", "null", "unknown", "n/a", "undefined"):
            serial = None

        # Pass 1: exact serial number match
        if serial:
            for item in self.client.search_items(str(serial).strip(), group_id):
                if self._has_serial(item, str(serial).strip().lower(), group_id):
                    log.info("Serial number match: '%s' → existing item %s", serial, item["id"])
                    return item

        # Pass 2: fuzzy name + manufacturer + model match
        if name and str(name).strip().lower() not in ("none", "null", "unknown", "n/a"):
            results = self.client.search_items(str(name).strip(), group_id)
            candidate = f"{manufacturer} {name} {model_number}".lower().strip()
            for item in results:
                existing = item.get("name", "").lower().strip()
                score = difflib.SequenceMatcher(None, candidate, existing).ratio()
                log.debug("Fuzzy score %.2f: '%s' vs '%s'", score, candidate, existing)
                if score >= self.threshold:
                    log.info(
                        "Fuzzy match (score=%.2f): '%s' → existing item %s",
                        score, name, item["id"],
                    )
                    return item

        return None
