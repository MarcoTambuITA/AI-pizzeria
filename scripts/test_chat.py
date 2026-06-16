#!/usr/bin/env python3
"""
Interactive text-based chat for testing the LLM + tools pipeline.

This is the Phase 2 synchronous test interface preserved for development.
It uses the new package structure but runs in text mode without audio.

Usage:
    python scripts/test_chat.py
"""

import os
import sys
import json

# Add project root to path for package imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from pizzeria.database.sync_db import init_db, get_restaurant_config, get_restaurant_zones, get_customer
from pizzeria.tools.booking import check_and_book_slot
from pizzeria.tools.geocoding import geocode_address
from pizzeria.config import get_system_prompt

from google import genai
from google.genai import types


FALLBACK_SYSTEM_PROMPT = """Sei la centralinista della Pizzeria Azzurra di Bovolone. Sii cordiale, concisa e parla come al telefono.

REGOLE:
1. All'inizio della telefonata potresti ricevere un CALLER_ID con lo storico del cliente. In tal caso, saluta chiedendo cosa vogliono ordinare, e quando si passa alla via puoi dire ad esempio "consegnamo sempre in via [Storico]?". Non chiedere MAI la via se non è necessario.
2. Estrai gli ingredienti in dialetto o gergali (es. "col verde" -> Gorgonzola, "zukky" -> Zukky, "patate" -> patatine fritte) e calcola quante pizze sono in totale e il loro prezzo approssimativo (fai finta che ogni pizza costi in media 8 euro se non hai un menù).
3. NON CHIEDERE MAI a quale paese o frazione appartiene la via. Quando il cliente ti dice la via, DEVI USARE IMMEDIATAMENTE il tool `geocode_address` per scoprirlo da sola.
4. Quando hai TUTTE le informazioni necessarie (nome cliente, pizze totali, zona recuperata dal geocode e orario), DEVI chiamare il tool `check_and_book_slot`.
5. Se il tool risponde con "status": "APPROVED", conferma al cliente l'orario e il prezzo calcolato dal tool.
6. Se il tool restituisce un rifiuto logistico o di quantità minima, LEGGI ATTENTAMENTE il campo "reason" e le "Istruzioni per LLM" e comportati ESATTAMENTE come ti viene detto.
"""


def geocode_address_wrapper(address_string: str) -> str:
    """Wrapper for the geocode tool."""
    return geocode_address(address_string)


def start_chat():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("❌ ERRORE: Manca la variabile d'ambiente GEMINI_API_KEY.")
        print("   Esegui 'export GEMINI_API_KEY=la_tua_chiave' prima di lanciare lo script.")
        manual_key = input("GEMINI_API_KEY: ").strip()
        if not manual_key:
            return
        api_key = manual_key

    client = genai.Client(api_key=api_key)

    print("\n--- INIZIALIZZAZIONE SISTEMA ---")
    init_db(seed_demo_data=True)
    print("--------------------------------\n")

    restaurant_id = 1

    # Build tenant-isolated booking wrapper
    def check_and_book_slot_wrapper(customer_name: str, zone_name: str,
                                     pizza_count: int, promised_time: str,
                                     pizza_cost: float) -> str:
        """Wrapper with restaurant_id captured via closure."""
        return check_and_book_slot(
            restaurant_id, customer_name, zone_name,
            pizza_count, promised_time, pizza_cost
        )

    # Load restaurant config and compile system prompt
    restaurant_config = get_restaurant_config(restaurant_id)
    zone_mapping = get_restaurant_zones(restaurant_id)
    system_prompt = get_system_prompt(restaurant_config, zone_mapping)

    # Initialize chat
    chat = client.chats.create(
        model="gemini-2.5-flash",
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.4,
            tools=[check_and_book_slot_wrapper, geocode_address_wrapper]
        )
    )

    print("🤖 AI: Pizzeria Azzurra, buonasera!")

    # Simulate Caller ID
    caller_id_context = (
        "CALLER_ID MATCH: Famiglia Antonielli. Storico indirizzo: Via della Sorgente. "
        "Ho appena risposto al telefono dicendo solo: 'Pizzeria Azzurra, buonasera!'. "
        "Ora attendi che il cliente parli."
    )
    chat.send_message(caller_id_context)

    while True:
        try:
            user_input = input("👤 Cliente: ")
        except (KeyboardInterrupt, EOFError):
            print("\nChiusura...")
            break

        if user_input.lower() in ['esci', 'quit', 'exit']:
            break

        try:
            response = chat.send_message(user_input)

            # Handle function calls
            while response.function_calls:
                parts = []
                for tool_call in response.function_calls:
                    if tool_call.name == "check_and_book_slot_wrapper":
                        args = tool_call.args
                        result = check_and_book_slot_wrapper(
                            customer_name=args.get("customer_name", "Sconosciuto"),
                            zone_name=args.get("zone_name", "Bovolone Centro"),
                            pizza_count=int(args.get("pizza_count", 1)),
                            promised_time=args.get("promised_time", "20:00"),
                            pizza_cost=float(args.get("pizza_cost", 8.0))
                        )
                        parts.append(types.Part.from_function_response(
                            name="check_and_book_slot_wrapper",
                            response={"result": result}
                        ))
                    elif tool_call.name == "geocode_address_wrapper":
                        args = tool_call.args
                        result = geocode_address_wrapper(
                            address_string=args.get("address_string", "")
                        )
                        print(f"⚙️ [TOOL] geocode_address('{args.get('address_string', '')}') → {result}")
                        parts.append(types.Part.from_function_response(
                            name="geocode_address_wrapper",
                            response={"result": result}
                        ))

                if parts:
                    response = chat.send_message(parts)

            if response.text:
                print(f"🤖 AI: {response.text}")

        except Exception as e:
            print(f"❌ [ERRORE]: {e}")


if __name__ == "__main__":
    start_chat()
