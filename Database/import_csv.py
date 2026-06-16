import os
import sys
import csv
import json

# Aggiunge LLM_writing al path per importare models e geocoding
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'LLM_writing'))

from models import Customer
import database
from geocoding import geocode_address


def import_from_csv(csv_filename="customers.csv"):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    csv_path = os.path.join(script_dir, csv_filename)
    
    if not os.path.exists(csv_path):
        print(f"❌ Errore: file {csv_path} non trovato!")
        return

    os.chdir(script_dir)
    print(f"📄 Lettura dati da {csv_filename}...")
    
    success_count = 0
    with open(csv_path, mode='r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            phone = row.get("phone_number", "").strip()
            name = row.get("name", "").strip()
            address = row.get("address", "").strip()
            notes = row.get("notes", "").strip()
            is_habitual = row.get("is_habitual", "1").strip() == "1"

            if not phone:
                continue

            # Geocodifica automatica
            zone_name = "Bovolone Centro"
            if address:
                geo_res_str = geocode_address(address)
                try:
                    geo_res = json.loads(geo_res_str)
                    if geo_res.get("status") == "FOUND":
                        zone_name = geo_res["zone_name"]
                    else:
                        print(f"⚠️ Via '{address}' non trovata. Impostata zona di default: Bovolone Centro")
                except Exception:
                    pass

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
            success_count += 1
            
    print(f"🎉 Importazione completata! Aggiunti/aggiornati {success_count} clienti.")

if __name__ == "__main__":
    import_from_csv()
