"""
Synchronous SQLite database layer.

Handles all direct database operations: schema initialization, CRUD for
orders, customers, restaurants, zones, and sessions. Uses WAL mode and
busy_timeout for improved concurrency.

This module is used by:
  - CLI scripts (add_customer.py, seed_customers.py)
  - The async wrapper (async_db.py) delegates to these functions via asyncio.to_thread()

Migrated from Database/database.py with production hardening:
  - WAL mode enabled for concurrent reads
  - busy_timeout prevents SQLITE_BUSY under load
  - init_db() no longer wipes existing data
  - Sessions table added for crash recovery
  - Orphan PROVISIONAL order cleanup
"""

import sqlite3
import json
import os
from typing import Optional

from loguru import logger

from pizzeria.database.models import Customer


# Default DB path: alongside this file
_DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pizzeria.db")

# Module-level override (set by config or tests)
_db_path: Optional[str] = None


def set_db_path(path: str) -> None:
    """Override the database file path. Must be called before any DB operation."""
    global _db_path
    _db_path = path


def get_db_path() -> str:
    """Return the active database file path."""
    return _db_path or _DEFAULT_DB_PATH


def get_connection() -> sqlite3.Connection:
    """
    Create a new SQLite connection with production settings.
    
    Enables WAL mode for concurrent readers and sets a 5-second
    busy timeout to avoid SQLITE_BUSY errors under load.
    """
    conn = sqlite3.connect(get_db_path())
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


# ==============================================================================
# SCHEMA INITIALIZATION
# ==============================================================================

def init_db(seed_demo_data: bool = False) -> None:
    """
    Initialize the database schema. Creates tables if they don't exist.
    
    Unlike the original version, this does NOT delete existing data.
    Demo data seeding is opt-in via the seed_demo_data flag.
    
    Args:
        seed_demo_data: If True, insert demo orders and Pizzeria Azzurra config.
                        Use for development/testing only.
    """
    conn = get_connection()
    cursor = conn.cursor()

    # Orders table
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
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)
        )
    ''')

    # Customers table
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

    # Restaurants table (multi-tenant configuration)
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

    # Restaurant delivery zones mapping
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS restaurant_zones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            restaurant_id INTEGER,
            zone_name TEXT,
            zone_type TEXT,
            FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)
        )
    ''')

    # Sessions table (Phase 3: crash recovery for active phone calls)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            restaurant_id INTEGER,
            phone_number TEXT,
            extracted_entities TEXT DEFAULT '{}',
            conversation_state TEXT DEFAULT 'greeting',
            started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_activity TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(restaurant_id) REFERENCES restaurants(id)
        )
    ''')

    # Cleanup orphaned PROVISIONAL orders (older than 15 minutes)
    cursor.execute('''
        DELETE FROM orders 
        WHERE status = 'PROVISIONAL' 
        AND created_at < datetime('now', '-15 minutes')
    ''')
    orphaned = cursor.rowcount
    if orphaned > 0:
        logger.warning(f"Cleaned up {orphaned} orphaned PROVISIONAL orders")

    # Cleanup expired sessions (older than 1 hour)
    cursor.execute('''
        DELETE FROM sessions 
        WHERE last_activity < datetime('now', '-1 hour')
    ''')

    if seed_demo_data:
        _seed_demo_data(cursor)

    conn.commit()
    conn.close()
    logger.info("📦 Database schema initialized", db_path=get_db_path())


def _seed_demo_data(cursor: sqlite3.Cursor) -> None:
    """Insert demo data for development/testing. Idempotent: skips if data exists."""

    # Check if Pizzeria Azzurra already exists
    cursor.execute('SELECT COUNT(*) FROM restaurants WHERE name = ?', ("Pizzeria Azzurra",))
    if cursor.fetchone()[0] > 0:
        logger.info("Demo data already present, skipping seed")
        return

    # Seed demo orders
    seed_orders = [
        (1, "Mario Rossi", "Bovolone Centro", 1, "19:30", "CONFIRMED", 8.50),
        (1, "Luigi Verdi", "San Pierino", 2, "19:40", "CONFIRMED", 15.00),
        (1, "Anna Neri", "Villafontana", 1, "20:00", "CONFIRMED", 9.00),
    ]
    cursor.executemany('''
        INSERT INTO orders (restaurant_id, customer_name, zone_name, pizza_count, promised_time, status, total_price)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', seed_orders)

    # Seed Pizzeria Azzurra configuration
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
        2,   # fleet_vehicles
        4,   # fleet_max_stops
        30,  # fleet_max_pizzas
        20,  # max_thermal_time (minutes)
        40,  # oven_capacity_15min
    )
    cursor.execute('''
        INSERT INTO restaurants (name, system_prompt, fleet_vehicles, fleet_max_stops, fleet_max_pizzas, max_thermal_time, oven_capacity_15min)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', pizzeria_azzurra)

    restaurant_id = cursor.lastrowid

    # Seed delivery zones
    zones = {
        "Bovolone Centro": "interne", "San Pierino": "interne", "Madonna": "interne",
        "Aie": "interne", "Baldoni": "interne", "Caltrane": "interne",
        "Crosare": "interne", "Casella": "interne", "Villafontana": "limitrofe",
        "Salizzole": "limitrofe", "Bionde": "limitrofe", "Concamarise": "limitrofe",
        "Tarmassia": "limitrofe", "Valmorsel": "limitrofe", "Asparetto": "limitrofe",
        "Ca' Degli Oppi": "periferiche_critiche", "Oppeano": "periferiche_critiche",
        "Bonavicina": "periferiche_critiche", "Sanguinetto": "periferiche_critiche",
    }
    zones_seed = [(restaurant_id, z_name, z_type) for z_name, z_type in zones.items()]
    cursor.executemany('''
        INSERT INTO restaurant_zones (restaurant_id, zone_name, zone_type)
        VALUES (?, ?, ?)
    ''', zones_seed)

    logger.info("📦 Demo data seeded: Pizzeria Azzurra with 3 sample orders and 19 zones")


# ==============================================================================
# ORDER OPERATIONS
# ==============================================================================

def add_provisional_order(restaurant_id: int, customer_name: str, zone_name: str,
                          pizza_count: int, promised_time: str, total_price: float) -> int:
    """
    Add an order with PROVISIONAL status and return its ID.
    
    PROVISIONAL orders are speculative — they exist in the DB so the VRP
    solver can evaluate feasibility including this new order. If the VRP
    succeeds, the order is committed; if it fails, the order is rolled back.
    """
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO orders (restaurant_id, customer_name, zone_name, pizza_count, promised_time, status, total_price)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (restaurant_id, customer_name, zone_name, pizza_count, promised_time, "PROVISIONAL", total_price))
    order_id = cursor.lastrowid
    conn.commit()
    conn.close()
    logger.info(f"📦 Created PROVISIONAL order id={order_id} for {customer_name} ({promised_time})")
    return order_id


def commit_provisional_order(order_id: int) -> None:
    """Confirm an order by changing its status to CONFIRMED."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('UPDATE orders SET status = "CONFIRMED" WHERE id = ?', (order_id,))
    conn.commit()
    conn.close()
    logger.info(f"📦 Order id={order_id} CONFIRMED")


def rollback_provisional_order(order_id: int) -> None:
    """Delete a PROVISIONAL order if the routing check fails (infeasible)."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM orders WHERE id = ?', (order_id,))
    conn.commit()
    conn.close()
    logger.info(f"📦 Order id={order_id} ROLLED BACK (infeasible)")


def get_active_orders(restaurant_id: int) -> list[dict]:
    """Return all active orders (CONFIRMED + PROVISIONAL) for a restaurant."""
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute(
        'SELECT * FROM orders WHERE status IN ("CONFIRMED", "PROVISIONAL") AND restaurant_id = ?',
        (restaurant_id,)
    )
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


# ==============================================================================
# CUSTOMER OPERATIONS
# ==============================================================================

def get_customer(phone_number: str) -> Optional[Customer]:
    """Look up a customer by phone number. Returns None if not found."""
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
    """Insert a new customer or update existing one using INSERT OR REPLACE."""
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
        json.dumps(customer.order_history_ids),
    ))
    conn.commit()
    conn.close()
    logger.info(f"👥 Customer {customer.phone_number} ({customer.name}) saved/updated")


def add_order_to_history(phone_number: str, order_id: str) -> None:
    """Link an order ID to a customer's order history."""
    customer = get_customer(phone_number)
    if customer:
        if order_id not in customer.order_history_ids:
            customer.order_history_ids.append(order_id)
            save_or_update_customer(customer)


# ==============================================================================
# RESTAURANT CONFIGURATION
# ==============================================================================

def get_restaurant_config(restaurant_id: int = 1) -> dict:
    """Return the configuration for a restaurant. Defaults to ID 1 (Pizzeria Azzurra)."""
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
    """Return the zone mapping (dict[zone_name] = zone_type) for a restaurant."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT zone_name, zone_type FROM restaurant_zones WHERE restaurant_id = ?', (restaurant_id,))
    rows = cursor.fetchall()
    conn.close()

    return {r[0]: r[1] for r in rows}


# ==============================================================================
# SESSION OPERATIONS (Phase 3: Crash Recovery)
# ==============================================================================

def create_session(session_id: str, restaurant_id: int, phone_number: Optional[str] = None) -> None:
    """Create a new session record for an active phone call."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT OR REPLACE INTO sessions (session_id, restaurant_id, phone_number)
        VALUES (?, ?, ?)
    ''', (session_id, restaurant_id, phone_number))
    conn.commit()
    conn.close()
    logger.info(f"📞 Session {session_id[:8]}... created for restaurant {restaurant_id}")


def update_session(session_id: str, entities: Optional[dict] = None,
                   state: Optional[str] = None) -> None:
    """Update session state and/or extracted entities."""
    conn = get_connection()
    cursor = conn.cursor()

    updates = ["last_activity = CURRENT_TIMESTAMP"]
    params = []

    if entities is not None:
        updates.append("extracted_entities = ?")
        params.append(json.dumps(entities))
    if state is not None:
        updates.append("conversation_state = ?")
        params.append(state)

    params.append(session_id)
    cursor.execute(f'UPDATE sessions SET {", ".join(updates)} WHERE session_id = ?', params)
    conn.commit()
    conn.close()


def get_session(session_id: str) -> Optional[dict]:
    """Retrieve a session by ID."""
    conn = get_connection()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM sessions WHERE session_id = ?', (session_id,))
    row = cursor.fetchone()
    conn.close()

    if row:
        data = dict(row)
        data['extracted_entities'] = json.loads(data['extracted_entities'])
        return data
    return None


def delete_session(session_id: str) -> None:
    """Remove a session record (call ended normally)."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM sessions WHERE session_id = ?', (session_id,))
    conn.commit()
    conn.close()
    logger.info(f"📞 Session {session_id[:8]}... cleaned up")


def cleanup_session_orders(session_id: str) -> None:
    """
    Roll back any PROVISIONAL orders associated with a session.
    Called on abrupt disconnection to prevent orphaned speculative orders.
    """
    session = get_session(session_id)
    if session:
        entities = session.get('extracted_entities', {})
        provisional_order_id = entities.get('provisional_order_id')
        if provisional_order_id:
            rollback_provisional_order(provisional_order_id)
            logger.warning(f"📦 Rolled back provisional order {provisional_order_id} for disconnected session {session_id[:8]}...")


# ==============================================================================
# STANDALONE EXECUTION (for testing)
# ==============================================================================

if __name__ == "__main__":
    init_db(seed_demo_data=True)
