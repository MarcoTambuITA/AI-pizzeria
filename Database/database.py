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
            customer_name TEXT,
            zone_name TEXT,
            pizza_count INTEGER,
            promised_time TEXT,
            status TEXT,
            total_price REAL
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
    
    # Svuota la tabella per avere un test pulito ad ogni esecuzione
    cursor.execute('DELETE FROM orders')
    
    # Inserisci i 3 ordini finti confermati (il "database attuale" richiesto)
    seed_orders = [
        ("Mario Rossi", "Bovolone Centro", 1, "19:30", "CONFIRMED", 8.50),
        ("Luigi Verdi", "San Pierino", 2, "19:40", "CONFIRMED", 15.00),
        ("Anna Neri", "Villafontana", 1, "20:00", "CONFIRMED", 9.00)
    ]
    
    cursor.executemany('''
        INSERT INTO orders (customer_name, zone_name, pizza_count, promised_time, status, total_price)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', seed_orders)
    
    conn.commit()
    conn.close()
    print("📦 [DB] Database inizializzato con 3 ordini confermati.")

def add_provisional_order(customer_name, zone_name, pizza_count, promised_time, total_price):
    """Aggiunge un ordine con stato PROVISIONAL e restituisce l'ID."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO orders (customer_name, zone_name, pizza_count, promised_time, status, total_price)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (customer_name, zone_name, pizza_count, promised_time, "PROVISIONAL", total_price))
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

def get_active_orders():
    """Restituisce tutti gli ordini (CONFIRMED + PROVISIONAL)."""
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM orders WHERE status IN ("CONFIRMED", "PROVISIONAL")')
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

if __name__ == "__main__":
    init_db()
