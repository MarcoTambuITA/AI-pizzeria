import sqlite3
import os
import sys

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pizzeria.db")

def get_connection():
    return sqlite3.connect(DB_PATH)

def list_restaurants():
    """Mostra tutti i ristoranti nel DB."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT id, name, fleet_max_pizzas FROM restaurants')
    rows = cursor.fetchall()
    conn.close()
    
    print("\n--- RISTORANTI ---")
    for row in rows:
        print(f"ID: {row[0]} | Nome: {row[1]} | Capacità Massima Pizze per Veicolo: {row[2]}")
    print("------------------\n")

def list_zones(restaurant_id: int):
    """Mostra tutte le zone configurate per un ristorante."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT id, zone_name, zone_type FROM restaurant_zones WHERE restaurant_id = ?', (restaurant_id,))
    rows = cursor.fetchall()
    conn.close()
    
    print(f"\n--- ZONE PER RISTORANTE ID {restaurant_id} ---")
    for row in rows:
        print(f"ID Zona: {row[0]} | Nome: {row[1]} | Tipo: {row[2]}")
    print("------------------------------------\n")

def add_zone(restaurant_id: int, zone_name: str, zone_type: str):
    """Aggiunge una nuova zona di consegna."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO restaurant_zones (restaurant_id, zone_name, zone_type)
        VALUES (?, ?, ?)
    ''', (restaurant_id, zone_name, zone_type))
    conn.commit()
    conn.close()
    print(f"✅ Zona '{zone_name}' ({zone_type}) aggiunta con successo per il ristorante ID {restaurant_id}.")

def update_fleet_capacity(restaurant_id: int, new_capacity: int):
    """Aggiorna la capacità massima di pizze trasportabili dai veicoli (es. 10 per scooter, 30 per auto)."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('UPDATE restaurants SET fleet_max_pizzas = ? WHERE id = ?', (new_capacity, restaurant_id))
    conn.commit()
    conn.close()
    print(f"✅ Capacità flotta aggiornata a {new_capacity} pizze per il ristorante ID {restaurant_id}.")

if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        print("Il database non esiste ancora. Esegui prima 'python database.py' per inizializzarlo.")
        sys.exit(1)
        
    while True:
        print("\n--- MENU AMMINISTRATIVO ---")
        print("1. Lista ristoranti")
        print("2. Lista zone di un ristorante")
        print("3. Aggiungi nuova zona")
        print("4. Modifica capacità flotta (Auto vs Scooter)")
        print("5. Esci")
        scelta = input("Scegli un'opzione (1-5): ")
        
        if scelta == '1':
            list_restaurants()
        elif scelta == '2':
            r_id = input("Inserisci ID ristorante (es. 1): ")
            list_zones(int(r_id))
        elif scelta == '3':
            r_id = input("Inserisci ID ristorante: ")
            nome = input("Nome della nuova via/frazione: ")
            print("Tipi disponibili: interne, limitrofe, periferiche_critiche")
            tipo = input("Tipo di zona: ")
            add_zone(int(r_id), nome, tipo)
        elif scelta == '4':
            r_id = input("Inserisci ID ristorante: ")
            cap = input("Nuova capacità massima pizze per veicolo (es. 30): ")
            update_fleet_capacity(int(r_id), int(cap))
        elif scelta == '5':
            print("Uscita...")
            break
        else:
            print("Opzione non valida.")
