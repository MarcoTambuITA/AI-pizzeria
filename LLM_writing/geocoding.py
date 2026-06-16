import os
import re

STREETS_FILE = os.path.join(os.path.dirname(__file__), "..", "Sources&Instruction", "tutte_le_vie")

STREET_TO_ZONE = {}

def load_streets():
    if not os.path.exists(STREETS_FILE):
        print(f"⚠️ [GEOCODING] Attenzione: file non trovato {STREETS_FILE}")
        return
        
    current_zone = None
    with open(STREETS_FILE, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('-'):
                continue
            
            # Identificazione delle macro sezioni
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
                    # Rimuoviamo il prefisso "Via ", "Viale " etc per rendere la ricerca più robusta
                    # Ma salviamo anche la stringa originale
                    STREET_TO_ZONE[lower_line] = current_zone

def geocode_address(address_string: str) -> str:
    """
    Cerca la via nel database locale.
    Verrà usato dal LLM come tool.
    """
    if not STREET_TO_ZONE:
        load_streets()
        
    addr_clean = address_string.lower().strip()
    
    # Rimuove i numeri civici alla fine per matchare solo la via
    addr_clean = re.sub(r'\s+\d+[a-z]*$', '', addr_clean).strip()
    
    # Se ha inserito "via " o simili all'inizio, proviamo a matchare la stringa intera
    if addr_clean in STREET_TO_ZONE:
        zone = STREET_TO_ZONE[addr_clean]
        return f'{{"status": "FOUND", "street": "{address_string}", "zone_name": "{zone}"}}'
        
    # Ricerca parziale (es. utente dice solo "Sorgente" o "della Sorgente")
    for street, zone in STREET_TO_ZONE.items():
        if addr_clean in street or street in addr_clean:
            return f'{{"status": "FOUND", "street": "{street.title()}", "zone_name": "{zone}"}}'
            
    return f'{{"status": "NOT_FOUND", "message": "Via non trovata. Chiedi gentilmente al cliente in che paese o frazione si trova la via."}}'
