import os
import json
import sys
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'Database'))
import database

from interpreter import check_and_book_slot
from geocoding import geocode_address
from google import genai
from google.genai import types

SYSTEM_PROMPT = """Sei la centralinista della Pizzeria Azzurra di Bovolone. Sii cordiale, concisa e parla come al telefono.

REGOLE:
1. All'inizio della telefonata potresti ricevere un CALLER_ID con lo storico del cliente. In tal caso, saluta chiedendo cosa vogliono ordinare, e quando si passa alla via puoi dire ad esempio "consegnamo sempre in via [Storico]?". Non chiedere MAI la via se non è necessario.
2. Estrai gli ingredienti in dialetto o gergali (es. "col verde" -> Gorgonzola, "zukky" -> Zukky, "patate" -> patatine fritte) e calcola quante pizze sono in totale e il loro prezzo approssimativo (fai finta che ogni pizza costi in media 8 euro se non hai un menù).
3. NON CHIEDERE MAI a quale paese o frazione appartiene la via. Quando il cliente ti dice la via, DEVI USARE IMMEDIATAMENTE il tool `geocode_address` per scoprirlo da sola.
4. Quando hai TUTTE le informazioni necessarie (nome cliente, pizze totali, zona recuperata dal geocode e orario), DEVI chiamare il tool `check_and_book_slot`.
5. Se il tool risponde con "status": "APPROVED", conferma al cliente l'orario e il prezzo calcolato dal tool.
6. Se il tool restituisce un rifiuto logistico o di quantità minima, LEGGI ATTENTAMENTE il campo "reason" e le "Istruzioni per LLM" e comportati ESATTAMENTE come ti viene detto (es. se ti dice di chiedere al pizzaiolo per ordini piccoli in periferia, fallo senza inventare scuse).
"""

# Rimosso il wrapper globale per isolare il tenant

def geocode_address_wrapper(address_string: str) -> str:
    """Cerca la via nel database locale per trovare a quale macro-zona o frazione appartiene. Usa questo tool appena il cliente ti dà la via!
    
    Args:
        address_string: Il nome della via (es. "Sorgente", "Via Roma").
    """
    return geocode_address(address_string)

def start_chat():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("❌ ERRORE: Manca la variabile d'ambiente GEMINI_API_KEY.")
        print("   Per favore esegui 'export GEMINI_API_KEY=la_tua_chiave' prima di lanciare lo script.")
        print("   Se non ne hai una, per il test puoi inserirla qui (premi invio per uscire):")
        manual_key = input("GEMINI_API_KEY: ").strip()
        if not manual_key:
            return
        api_key = manual_key

    client = genai.Client(api_key=api_key)
    
    print("\n--- INIZIALIZZAZIONE SISTEMA ---")
    database.init_db()
    print("--------------------------------\n")
    
    # ID del tenant per questa sessione
    restaurant_id = 1
    
    # Costruiamo il wrapper interno così cattura restaurant_id nella closure (Tenant Isolation)
    def check_and_book_slot_wrapper(customer_name: str, zone_name: str, pizza_count: int, promised_time: str, pizza_cost: float) -> str:
        """Inserisce l'ordine nel routing per verificare se è logisticamente fattibile. Ritorna una stringa JSON.
        
        Args:
            customer_name: Nome del cliente.
            zone_name: Zona della consegna (es. 'Bovolone Centro', 'San Pierino', 'Villafontana', 'Salizzole', 'Asparetto').
            pizza_count: Numero totale di pizze.
            promised_time: Orario concordato nel formato HH:MM.
            pizza_cost: Costo calcolato delle pizze.
        """
        return check_and_book_slot(restaurant_id, customer_name, zone_name, pizza_count, promised_time, pizza_cost)

    restaurant_config = database.get_restaurant_config(restaurant_id)
    raw_prompt = restaurant_config.get("system_prompt", SYSTEM_PROMPT)
    
    # Preleviamo le zone consentite dal DB per popolare il template
    zone_mapping = database.get_restaurant_zones(restaurant_id)
    allowed_zones_str = ", ".join(zone_mapping.keys())
    
    # Compilazione del Template del Prompt
    system_prompt = raw_prompt.format(
        restaurant_name=restaurant_config.get("name", "Pizzeria Sconosciuta"),
        allowed_zones=allowed_zones_str
    )
    
    # Inizializziamo la chat con il system prompt e i tools
    chat = client.chats.create(
        model="gemini-2.5-flash",
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.4,
            tools=[check_and_book_slot_wrapper, geocode_address_wrapper]
        )
    )

    print("🤖 AI: Pizzeria Azzurra, buonasera!")
    
    # Aggiungiamo il contesto di partenza per il modello (Simulazione Caller ID)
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
            
            # Gestione manuale del Function Calling
            while response.function_calls:
                parts = []
                for tool_call in response.function_calls:
                    if tool_call.name == "check_and_book_slot_wrapper":
                        args = tool_call.args
                        function_response_str = check_and_book_slot_wrapper(
                            customer_name=args.get("customer_name", "Sconosciuto"),
                            zone_name=args.get("zone_name", "Bovolone Centro"),
                            pizza_count=int(args.get("pizza_count", 1)),
                            promised_time=args.get("promised_time", "20:00"),
                            pizza_cost=float(args.get("pizza_cost", 8.0))
                        )
                        parts.append(types.Part.from_function_response(
                            name="check_and_book_slot_wrapper",
                            response={"result": function_response_str}
                        ))
                    elif tool_call.name == "geocode_address_wrapper":
                        args = tool_call.args
                        function_response_str = geocode_address_wrapper(
                            address_string=args.get("address_string", "")
                        )
                        print(f"⚙️ [TOOL ESEGUITO DA LLM] geocode_address_wrapper({args.get('address_string', '')}) -> {function_response_str}")
                        parts.append(types.Part.from_function_response(
                            name="geocode_address_wrapper",
                            response={"result": function_response_str}
                        ))
                
                if parts:
                    # Invia i risultati dei tool al modello e ricevi nuova risposta
                    response = chat.send_message(parts)
            
            if response.text:
                print(f"🤖 AI: {response.text}")
                    
        except Exception as e:
            print(f"❌ [ERRORE DI COMUNICAZIONE]: {e}")

if __name__ == "__main__":
    start_chat()
