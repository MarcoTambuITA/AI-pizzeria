"""
Geocoding tool: maps street addresses to delivery zones.

Searches a local database of streets (tutte_le_vie file) to resolve
user-provided addresses to their macro-zone (e.g., "Bovolone Centro",
"Salizzole", "Oppeano"). Used as an LLM tool so the AI never needs
to ask the customer which neighborhood they're in.

Phase 4 TODO: Replace with Google Maps Geocoding API for live resolution.

Migrated from LLM_writing/geocoding.py — logic preserved, imports fixed.
"""

import os
import re
from typing import Optional

from loguru import logger


# Path to the street database file
# Searches multiple possible locations for compatibility
_STREETS_FILE_CANDIDATES = [
    os.path.join(os.path.dirname(__file__), "..", "..", "Sources_Instruction", "tutte_le_vie"),
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "Sources_Instruction", "tutte_le_vie"),
]

STREET_TO_ZONE: dict[str, str] = {}


def _find_streets_file() -> Optional[str]:
    """Locate the streets database file across possible paths."""
    for path in _STREETS_FILE_CANDIDATES:
        resolved = os.path.abspath(path)
        if os.path.exists(resolved):
            return resolved
    return None


def load_streets() -> None:
    """
    Parse the tutte_le_vie file and build the street-to-zone lookup table.
    
    The file has sections like:
        Vie di Bovolone:
        Via Roma
        Via Garibaldi
        ...
        Vie di Salizzole:
        Via Mantova
        ...
    """
    streets_file = _find_streets_file()
    if not streets_file:
        logger.warning("⚠️ Streets database file (tutte_le_vie) not found. Geocoding will be limited.")
        return

    current_zone = None
    loaded_count = 0

    with open(streets_file, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('-'):
                continue

            # Detect section headers
            lower_line = line.lower()
            if lower_line.startswith('vie di bovolone:'):
                current_zone = "Bovolone Centro"
            elif lower_line.startswith('vie di salizzole:'):
                current_zone = "Salizzole"
            elif lower_line.startswith('vie di concamarise:'):
                current_zone = "Concamarise"
            elif lower_line.startswith('vie di villafontana:'):
                current_zone = "Villafontana"
            elif lower_line.startswith('vie di oppeano:'):
                current_zone = "Oppeano"
            else:
                if current_zone:
                    STREET_TO_ZONE[lower_line] = current_zone
                    loaded_count += 1

    logger.info(f"📍 Loaded {loaded_count} streets across {len(set(STREET_TO_ZONE.values()))} zones")


def geocode_address(address_string: str) -> str:
    """
    Resolve a street address to its delivery zone.
    
    Used by the LLM as a tool call. Returns a JSON string with:
      - status: "FOUND" or "NOT_FOUND"
      - street: The matched street name
      - zone_name: The delivery zone (e.g., "Bovolone Centro")
    
    Args:
        address_string: The street name provided by the customer.
    
    Returns:
        JSON string with geocoding result.
    """
    if not STREET_TO_ZONE:
        load_streets()

    addr_clean = address_string.lower().strip()

    # Strip house numbers from the end (e.g., "Via Roma 42" → "Via Roma")
    addr_clean = re.sub(r'\s+\d+[a-z]*$', '', addr_clean).strip()

    # Exact match first
    if addr_clean in STREET_TO_ZONE:
        zone = STREET_TO_ZONE[addr_clean]
        logger.info(f"📍 Geocoded '{address_string}' → {zone} (exact match)")
        return f'{{"status": "FOUND", "street": "{address_string}", "zone_name": "{zone}"}}'

    # Partial/fuzzy match (e.g., user says "Sorgente" and we have "via della sorgente")
    for street, zone in STREET_TO_ZONE.items():
        if addr_clean in street or street in addr_clean:
            logger.info(f"📍 Geocoded '{address_string}' → {zone} (partial match: {street})")
            return f'{{"status": "FOUND", "street": "{street.title()}", "zone_name": "{zone}"}}'

    logger.warning(f"📍 Geocode FAILED for '{address_string}'")
    return '{"status": "NOT_FOUND", "message": "Via non trovata. Chiedi gentilmente al cliente in che paese o frazione si trova la via."}'
