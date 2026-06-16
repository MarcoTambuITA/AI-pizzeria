import os
import sys

# Aggiungiamo la directory principale LLM_writing per poter importare models
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "LLM_writing"))

from models import Customer
import database

def seed_test_customers():
    # Assicuriamoci che il DB sia inizializzato
    database.init_db()
    
    customers_to_add = [
        Customer(
            phone_number="+393401234567",
            name="Famiglia Antonielli",
            address="Via della Sorgente 179",
            zone_name="Bovolone Centro",
            notes="Suonare il campanello 'Antonielli', secondo piano",
            is_habitual=True,
            order_history_ids=["1"]
        ),
        Customer(
            phone_number="+393459876543",
            name="Luigi Verdi",
            address="Via San Pierino 12",
            zone_name="San Pierino",
            notes="Consegnare sul retro vicino al garage",
            is_habitual=False,
            order_history_ids=["2"]
        ),
        Customer(
            phone_number="+393335557777",
            name="Famiglia Rossi",
            address="Via Roma 5",
            zone_name="Villafontana",
            notes="Hanno un cane marrone in giardino, chiamare prima di suonare",
            is_habitual=True,
            order_history_ids=["3"]
        )
    ]
    
    print("👥 Aggiunta dei clienti in anagrafica...")
    for customer in customers_to_add:
        database.save_or_update_customer(customer)
        
    print("✅ Seed completato con successo!")

if __name__ == "__main__":
    script_dir = os.path.dirname(os.path.abspath(__file__))
    os.chdir(script_dir)
    seed_test_customers()
