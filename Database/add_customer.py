import os
import sys
import json

# Aggiunge LLM_writing al path per importare models e geocoding
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'LLM_writing'))

from models import Customer
import database
from geocoding import geocode_address


def get_input(prompt, default=""):
    val = input(prompt).strip()
    return val if val else default

def interactive_add():
    print("=========================================")
    print("      INSERIMENTO NUOVO CLIENTE          ")
    print("=========================================")
    
    phone = get_input("📞 Numero di telefono (es. +393401234567): ")
    if not phone:
        print("❌ Il numero di telefono è obbligatorio!")
        return

    # Controlla se il cliente esiste già
    existing = database.get_customer(phone)
    if existing:
        print(f"⚠️ Un cliente con questo numero esiste già: {existing.name} ({existing.address})")
        scelta = get_input("Vuoi sovrascriverlo? (s/N): ").lower()
        if scelta != 's':
            print("Operazione annullata.")
            return

    name = get_input("👤 Nome / Cognome Famiglia: ")
    address = get_input("🏠 Indirizzo (es. Via della Sorgente 179): ")
    
    # Geocodifica automatica della via
    zone_name = "Bovolone Centro"  # Default fallback
    if address:
        geo_res_str = geocode_address(address)
        try:
            geo_res = json.loads(geo_res_str)
            if geo_res.get("status") == "FOUND":
                zone_name = geo_res["zone_name"]
                print(f"📍 Zona rilevata automaticamente: {zone_name}")
            else:
                print("⚠️ Via non trovata nell'anagrafica vie locale.")
                zone_name = get_input("Inserisci manualmente il paese o frazione (es. Salizzole, Asparetto, Villafontana): ", default="Bovolone Centro")
        except Exception:
            pass
    else:
        zone_name = get_input("Paese o frazione (es. Bovolone Centro): ", default="Bovolone Centro")

    notes = get_input("📝 Note per il consegnatore (es. scala B, citofono 4): ")
    
    is_habitual_input = get_input("⭐ Cliente abituale? (S/n): ", default="s").lower()
    is_habitual = is_habitual_input == 's'

    # Crea il modello Customer
    customer = Customer(
        phone_number=phone,
        name=name,
        address=address,
        zone_name=zone_name,
        notes=notes,
        is_habitual=is_habitual,
        order_history_ids=[]
    )
    
    database.save_or_update_customer(customer)
    print("✅ Cliente inserito con successo!")

if __name__ == "__main__":
    # Cambia cartella per gestire correttamente pizzeria.db
    script_dir = os.path.dirname(os.path.abspath(__file__))
    os.chdir(script_dir)
    
    try:
        while True:
            interactive_add()
            print("\n-----------------------------------------")
            ancora = get_input("Vuoi aggiungere un altro cliente? (s/N): ").lower()
            if ancora != 's':
                print("Arrivederci!")
                break
    except KeyboardInterrupt:
        print("\nUscita...")
