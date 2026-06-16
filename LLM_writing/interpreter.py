import os
import json
import sys
sys.path.append(os.path.join(os.path.dirname(__file__), '..', 'Database'))
import database

import routing_engine
import models

# ==============================================================================
# TOOL / FUNZIONE (Ponte dinamico con DB e Routing)
# ==============================================================================
def check_and_book_slot(restaurant_id: int, customer_name: str, zone_name: str, pizza_count: int, promised_time: str, pizza_cost: float):
    """
    Simula la Tool Call eseguita dall'LLM.
    Scrive lo stato provvisorio nel DB, tenta il routing e consolida o fa rollback.
    """
    print(f"\n⚙️ [TOOL] L'AI prova ad inserire: {pizza_count} pizze per {customer_name} ({zone_name}) alle {promised_time}...")
    
    # Controllo Ordine Minimo Zone Periferiche
    zone_mapping = database.get_restaurant_zones(restaurant_id)
    zone_type = zone_mapping.get(zone_name, models.ZoneType.INTERNE.value)
    
    if zone_type == models.ZoneType.PERIFERICHE_CRITICHE.value and pizza_count < 6:
        print(f"⚙️ [ROUTING] ERRORE! Zona periferica ({zone_name}) richiede minimo 6 pizze.")
        return json.dumps({
            "status": "REJECTED_MINIMUM_ORDER",
            "reason": f"Zona periferica ({zone_name}) richiede minimo 6 pizze per consegna automatica. Ordinate: {pizza_count}. Istruzione per LLM: Chiedi scusa e dì che per distanze del genere devi chiedere il permesso al pizzaiolo, chiedendo di attendere in linea."
        })
        
    # 1. Inserisci ordine provvisorio nel DB
    total_price = pizza_cost + 1.00 # 1.00€ delivery fee fissa
    order_id = database.add_provisional_order(restaurant_id, customer_name, zone_name, pizza_count, promised_time, total_price)
    
    # 2. Richiama il routing engine dinamico (che legge l'intero DB aggiornato)
    is_feasible, details = routing_engine.solve_vrp(restaurant_id)
    
    # 3. Valuta l'esito logistico
    if is_feasible:
        database.commit_provisional_order(order_id)
        print("⚙️ [ROUTING] OK! Soluzione logistica trovata:\n" + details)
        return json.dumps({
            "status": "APPROVED",
            "promised_time": promised_time,
            "total_price": total_price
        })
    else:
        database.rollback_provisional_order(order_id)
        print("⚙️ [ROUTING] ERRORE! Soluzione INFEASIBLE (troppe pizze, limiti temporali sforati).")
        return json.dumps({
            "status": "REJECTED_LOGISTICS",
            "reason": "A quell'orario non c'è spazio logistico (troppe pizze o tempo in auto sforato). Istruzione per LLM: Non rifiutare l'ordine categoricamente. Proponi un orario alternativo (massimo 30 min prima/dopo) oppure dì che devi chiedere alla centralinista/pizzaiolo."
        })

# ==============================================================================
# INTERPRETE LLM (Logica e Test)
# ==============================================================================
def chat_with_customer(user_input: str, tool_args_mock: dict):
    """
    Simula l'interazione con l'LLM, usando un dict in input al posto di parsarli dall'API.
    """
    print("="*60)
    print(f"📞 [CLIENTE]: \"{user_input}\"")
    print("🧠 [LLM THINKING]: Estrazione entità tramite NLP...")
    
    # Esecuzione del tool con gli argomenti "estratti" (simulati)
    tool_response_str = check_and_book_slot(**tool_args_mock)
    tool_response = json.loads(tool_response_str)
    
    if tool_response["status"] == "APPROVED":
        final_answer = (
            f"Perfetto {tool_args_mock['customer_name']}! Le confermo l'ordine per "
            f"le {tool_response['promised_time']}. Il totale è di {tool_response['total_price']:.2f} euro, "
            f"consegna inclusa. A dopo!"
        )
        print(f"🤖 [AI CENTRALINISTA]: \"{final_answer}\"")
    else:
        final_answer = (
            f"Mi dispiace {tool_args_mock['customer_name']}, ma per le {tool_args_mock['promised_time']} "
            f"abbiamo il giro dei fattorini completissimo per la sua zona o tempi d'attesa troppo lunghi. "
            f"Andrebbe bene anticipare alle 20:00 o posticipare alle 21:00?"
        )
        print(f"🤖 [AI CENTRALINISTA]: \"{final_answer}\"")
    print("="*60)


if __name__ == "__main__":
    # Inizializziamo il DB con i 3 ordini base (Bovolone 19:30, San Pierino 19:40, Villafontana 20:00)
    print("\n--- INIZIALIZZAZIONE SISTEMA ---")
    database.init_db()
    
    # TEST 1: ORDINE FATTIBILE
    # Un ordine tranquillo: 2 pizze ad Asparetto per le 19:30
    test_1 = "Ciao, sono il signor Bianchi. Vorrei 2 capricciose ad Asparetto per le 19 e mezza."
    mock_args_1 = {
        "restaurant_id": 1,
        "customer_name": "Signor Bianchi",
        "zone_name": "Asparetto",
        "pizza_count": 2,
        "promised_time": "19:30",
        "pizza_cost": 16.00
    }
    chat_with_customer(test_1, mock_args_1)
    
    # TEST 2: ORDINE IMPOSSIBILE (FALLIMENTO PROGRAMMATO)
    # Cerchiamo di mettere 11 pizze a Salizzole per le 19:30.
    # Abbiamo impostato nel router una capienza max di 10 pizze per driver per testare il fallimento! (Ora alzato a 30, test fallirà solo sopra 30 o cambiamo qui)
    # Aggiorniamo il test a 31 pizze per superare il nuovo limite di 30 per auto!
    test_2 = "Siamo 31 persone a Salizzole. Facciamo 31 pizze normali miste per le sette e mezza."
    mock_args_2 = {
        "restaurant_id": 1,
        "customer_name": "Gruppo Salizzole",
        "zone_name": "Salizzole",
        "pizza_count": 31,
        "promised_time": "19:30",
        "pizza_cost": 248.00
    }
    chat_with_customer(test_2, mock_args_2)
