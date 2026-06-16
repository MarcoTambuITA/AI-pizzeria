import sqlite3
import json
import os
import sys

# Aggiunge LLM_writing al path per importare models
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'LLM_writing'))
from models import Customer

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pizzeria.db")


def get_connection():
    return sqlite3.connect(DB_PATH)

def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    
    # Crea la tabella ordini (semplificata per il routing)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            restaurant_id INTEGER,
            customer_name TEXT,
            zone_name TEXT,
            pizza_count INTEGER,
            promised_time TEXT,
            status TEXT,
            total_price REAL,
            FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)
        )
    ''')
    
    # Crea la tabella customers
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS customers (
            phone_number TEXT PRIMARY KEY,
            name TEXT,
            address TEXT,
            zone_name TEXT,
            notes TEXT,
            is_habitual BOOLEAN DEFAULT 0,
            order_history_ids TEXT DEFAULT '[]',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Crea la tabella restaurants per le configurazioni multi-tenant
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS restaurants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            system_prompt TEXT,
            fleet_vehicles INTEGER,
            fleet_max_stops INTEGER,
            fleet_max_pizzas INTEGER,
            max_thermal_time INTEGER,
            oven_capacity_15min INTEGER
        )
    ''')
    
    # Crea la tabella per mappare le zone di consegna per ogni ristorante
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS restaurant_zones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            restaurant_id INTEGER,
            zone_name TEXT,
            zone_type TEXT,
            FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)
        )
    ''')
    
    # Svuota le tabelle per avere un test pulito ad ogni esecuzione
    cursor.execute('DELETE FROM orders')
    cursor.execute('DELETE FROM restaurant_zones')
    cursor.execute('DELETE FROM restaurants')
    
    # Inserisci i 3 ordini finti confermati (il "database attuale" richiesto)
    seed_orders = [
        (1, "Mario Rossi", "Bovolone Centro", 1, "19:30", "CONFIRMED", 8.50),
        (1, "Luigi Verdi", "San Pierino", 2, "19:40", "CONFIRMED", 15.00),
        (1, "Anna Neri", "Villafontana", 1, "20:00", "CONFIRMED", 9.00)
    ]
    
    cursor.executemany('''
        INSERT INTO orders (restaurant_id, customer_name, zone_name, pizza_count, promised_time, status, total_price)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', seed_orders)
    
    # Inserisci la configurazione iniziale per Pizzeria Azzurra
    # Il prompt ora usa i template parametrici {restaurant_name} e {allowed_zones}
    pizzeria_azzurra = (
        "Pizzeria Azzurra",
        """Sei la centralinista di {restaurant_name}. Sii cordiale, concisa e parla come al telefono. Consegniamo nelle seguenti zone: {allowed_zones}. 
Se un cliente chiede di consegnare fuori da queste zone, scusati e di' che non arrivate fin lì.

REGOLE:
1. All'inizio della telefonata potresti ricevere un CALLER_ID con lo storico del cliente. In tal caso, saluta chiedendo cosa vogliono ordinare. Non chiedere MAI la via se non è necessario.
2. Estrai gli ingredienti in dialetto o gergali (es. "col verde" -> Gorgonzola, "zukky" -> Zukky) e calcola quante pizze sono in totale.
3. NON CHIEDERE MAI a quale paese o frazione appartiene la via. Usa IMMEDIATAMENTE il tool `geocode_address` per scoprirlo.
4. Quando hai TUTTE le informazioni necessarie, DEVI chiamare il tool `check_and_book_slot`.
5. Se il tool risponde "APPROVED", conferma al cliente l'orario.
6. Se il tool restituisce un rifiuto (es. minimo pizze non raggiunto per zone critiche), comportati come indicato nelle 'Istruzioni per LLM' all'interno del "reason" restituito.""",
        2,  # fleet_vehicles
        4,  # fleet_max_stops
        30, # fleet_max_pizzas (Modificato da 10 a 30 per gestire le automobili)
        20, # max_thermal_time
        40  # oven_capacity_15min
    )
    cursor.execute('''
        INSERT INTO restaurants (name, system_prompt, fleet_vehicles, fleet_max_stops, fleet_max_pizzas, max_thermal_time, oven_capacity_15min)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', pizzeria_azzurra)
    
    restaurant_id = cursor.lastrowid
    
    # Seed restaurant zones
    zones = {
        "Bovolone Centro": "interne", "San Pierino": "interne", "Madonna": "interne",
        "Aie": "interne", "Baldoni": "interne", "Caltrane": "interne",
        "Crosare": "interne", "Casella": "interne", "Villafontana": "limitrofe",
        "Salizzole": "limitrofe", "Bionde": "limitrofe", "Concamarise": "limitrofe",
        "Tarmassia": "limitrofe", "Valmorsel": "limitrofe", "Asparetto": "limitrofe",
        "Ca' Degli Oppi": "periferiche_critiche", "Oppeano": "periferiche_critiche",
        "Bonavicina": "periferiche_critiche", "Sanguinetto": "periferiche_critiche"
    }
    zones_seed = [(restaurant_id, z_name, z_type) for z_name, z_type in zones.items()]
    cursor.executemany('''
        INSERT INTO restaurant_zones (restaurant_id, zone_name, zone_type)
        VALUES (?, ?, ?)
    ''', zones_seed)
    
    conn.commit()
    conn.close()
    print("📦 [DB] Database inizializzato con ordini confermati e profilo Pizzeria Azzurra.")

def add_provisional_order(restaurant_id, customer_name, zone_name, pizza_count, promised_time, total_price):
    """Aggiunge un ordine con stato PROVISIONAL e restituisce l'ID."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO orders (restaurant_id, customer_name, zone_name, pizza_count, promised_time, status, total_price)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (restaurant_id, customer_name, zone_name, pizza_count, promised_time, "PROVISIONAL", total_price))
    order_id = cursor.lastrowid
    conn.commit()
    conn.close()
    print(f"📦 [DB] Creato ordine PROVVISORIO id={order_id} per {customer_name} ({promised_time})")
    return order_id

def commit_provisional_order(order_id):
    """Conferma l'ordine cambiando lo stato in CONFIRMED."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('UPDATE orders SET status = "CONFIRMED" WHERE id = ?', (order_id,))
    conn.commit()
    conn.close()
    print(f"📦 [DB] Ordine id={order_id} CONFERMATO e salvato nello stato definitivo.")

def rollback_provisional_order(order_id):
    """Elimina l'ordine se il routing fallisce (Infeasible)."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM orders WHERE id = ?', (order_id,))
    conn.commit()
    conn.close()
    print(f"📦 [DB] Ordine id={order_id} ANNULLATO (Rollback) per mancata fattibilità logistica.")

def get_active_orders(restaurant_id: int):
    """Restituisce tutti gli ordini (CONFIRMED + PROVISIONAL) per un ristorante specifico."""
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM orders WHERE status IN ("CONFIRMED", "PROVISIONAL") AND restaurant_id = ?', (restaurant_id,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def get_customer(phone_number: str) -> Customer | None:
    """Cerca un cliente nel DB tramite il numero di telefono."""
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM customers WHERE phone_number = ?', (phone_number,))
    row = cursor.fetchone()
    conn.close()
    
    if row:
        data = dict(row)
        data['is_habitual'] = bool(data['is_habitual'])
        data['order_history_ids'] = json.loads(data['order_history_ids'])
        return Customer(**data)
    return None

def save_or_update_customer(customer: Customer) -> None:
    """Inserisce un nuovo cliente o ne aggiorna i dati usando INSERT OR REPLACE."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT OR REPLACE INTO customers 
        (phone_number, name, address, zone_name, notes, is_habitual, order_history_ids)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (
        customer.phone_number, 
        customer.name, 
        customer.address, 
        customer.zone_name, 
        customer.notes, 
        int(customer.is_habitual), 
        json.dumps(customer.order_history_ids)
    ))
    conn.commit()
    conn.close()
    print(f"👥 [DB] Cliente {customer.phone_number} ({customer.name}) salvato/aggiornato in anagrafica.")

def add_order_to_history(phone_number: str, order_id: str) -> None:
    """Tiene traccia del legame tra il cliente e l'ordine effettuato."""
    customer = get_customer(phone_number)
    if customer:
        if order_id not in customer.order_history_ids:
            customer.order_history_ids.append(order_id)
            save_or_update_customer(customer)

def get_restaurant_config(restaurant_id: int = 1) -> dict:
    """Restituisce la configurazione di un ristorante. Di default prende il primo (Pizzeria Azzurra)."""
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM restaurants WHERE id = ?', (restaurant_id,))
    row = cursor.fetchone()
    conn.close()
    
    if row:
        return dict(row)
    return {}

def get_restaurant_zones(restaurant_id: int) -> dict:
    """Restituisce il mapping delle zone (dict[zone_name] = zone_type) per un ristorante dal database relazionale."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT zone_name, zone_type FROM restaurant_zones WHERE restaurant_id = ?', (restaurant_id,))
    rows = cursor.fetchall()
    conn.close()
    
    mapping = {}
    for r in rows:
        mapping[r[0]] = r[1]
    return mapping

if __name__ == "__main__":
    init_db()
