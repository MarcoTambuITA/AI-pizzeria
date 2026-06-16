# Pizzeria AI Voice Assistant

Agente vocale basato su LLM (Gemini 2.5 Flash) progettato per automatizzare gli ordini telefonici di una pizzeria di Bovolone, con un sistema di routing logistico avanzato integrato.

## Funzionalità Principali

- **Caller ID Storico**: Riconoscimento automatico dei clienti storici basato sul numero di telefono per proporre ordini e indirizzi abituali già dal primo squillo.
- **Riconoscimento del Dialetto**: Capacità di comprendere ingredienti in dialetto locale o espressioni gergali (es. "col verde" per gorgonzola, "zukky").
- **Geolocalizzazione Automatica delle Vie**: Risoluzione autonoma delle vie locali alle rispettive frazioni o zone (es. "Bovolone Centro", "Salizzole", "Oppeano") tramite un database locale, senza dover interrogare direttamente l'utente sulla sua frazione.
- **Motore di Routing (VRPTW)**: Ottimizzazione dei giri dei fattorini in tempo reale tramite Google OR-Tools. Gestisce tempi di viaggio dinamici tra zone (Interne, Limitrofe, Periferiche Critiche), vincoli di capacità delle borse termiche (volume pizze e numero fermate) e orari promessi (Time Windows e rispetto del vincolo "pizze calde").

## Architettura Tecnica

- **Database (SQLite)**: Archiviazione permanente di ordini (con gestione di stati provvisori `PROVISIONAL` e confermati `CONFIRMED`) e anagrafiche clienti.
- **Modelli Dati (Pydantic)**: Definizione rigorosa di entità come `Zone`, `Customer`, `Pizza`, `Order` e `Route` tramite validazione dei tipi in `models.py`.
- **Motore Logistico (Google OR-Tools)**: Risolutore Vehicle Routing Problem with Time Windows (VRPTW) integrato in `routing_engine.py` per approvare o rifiutare un orario logistico.
- **Semantica e Chatbot (Gemini 2.5 Flash)**: Gestione conversazionale tramite Function Calling in `test_chat.py` per chiamare tool come la geolocalizzazione o la verifica del routing durante la telefonata.

## Come Avviare l'Applicazione

L'applicazione è già installata e pronta all'uso nel tuo ambiente virtuale isolato. Per avviarla:

1. **Attiva l'ambiente virtuale (richiesto ad ogni nuovo terminale):**
```bash
cd /Users/marcotamburini/Desktop/USF/PROJECTS/Pizzeria+Sources/Pizzeria
source .venv12/bin/activate
```
*(Il prompt del terminale mostrerà `(.venv12)`).*

2. **Avvia il server o i test:**
- Per avviare il test WebRTC vocale dal browser: `python3 -m pizzeria.pipeline.agent`
- Per avviare il server WebSocket Twilio: `python3 -m pizzeria.server.app`

## Installazione da Zero (In caso di problemi)

Se in futuro avrai bisogno di reinstallare tutto da capo (ad esempio se elimini la cartella `.venv12`), il progetto richiede **Python 3.12** e il compilatore **LLVM 20** per compilare correttamente le librerie audio su macOS. 

Esegui esattamente questo blocco di comandi nel terminale:

```bash
cd /Users/marcotamburini/Desktop/USF/PROJECTS/Pizzeria+Sources/Pizzeria

# 1. Installa Python 3.12 e il compilatore LLVM 20 via Homebrew
brew install python@3.12 llvm@20

# 2. Crea e attiva l'ambiente virtuale isolato
/usr/local/opt/python@3.12/bin/python3.12 -m venv .venv12
source .venv12/bin/activate

# 3. Collega il compilatore corretto per la libreria audio (llvmlite)
export LLVM_CONFIG=/usr/local/opt/llvm@20/bin/llvm-config
export LLVM_DIR=/usr/local/opt/llvm@20/lib/cmake/llvm

# 4. Installa llvmlite e poi il resto del progetto
pip install --upgrade pip
pip install llvmlite
pip install -e ".[dev]"
```

Ricorda di inserire le tue chiavi API nel file `.env` copiandole dal file `.env.example`.

## Struttura del Progetto

```text
Pizzeria/
├── Database/
│   ├── database.py         # Gestione connessioni SQLite e query (CRUD ordini e clienti).
│   ├── add_customer.py     # Script utility per aggiungere nuovi clienti.
│   ├── seed_customers.py   # Popolamento iniziale del database con clienti demo.
│   ├── import_csv.py       # Importazione anagrafiche clienti da file CSV.
│   ├── pizzeria.db         # Database SQLite effettivo.
│   └── customers.csv       # File sorgente delle anagrafiche.
├── LLM_writing/
│   ├── routing_engine.py   # Risolutore logistico VRPTW (OR-Tools) per i giri dei fattorini.
│   ├── geocoding.py        # Mappatura e risoluzione stringhe vie in macro-zone/frazioni.
│   ├── test_chat.py        # Chatbot interattivo e Agent Loop con Gemini e i tool.
│   ├── interpreter.py      # Integrazione logica tra le risposte del LLM e il Backend.
│   └── models.py           # Modelli Pydantic per validazione schemi di zone, ordini, etc.
├── Testing/                # Directory contenente script di test.
├── Call/                   # File e logiche relativi alla gestione delle chiamate vocali.
├── Output/                 # Dati generati e output prodotti durante l'esecuzione.
└── VRPTW/                  # Test e prototipi standalone sul routing e i tempi.
```

---

# Pizzeria AI Voice Assistant (English Version)

An LLM-based voice assistant (powered by Gemini 2.5 Flash) designed to automate phone orders for a pizzeria in Bovolone, fully integrated with an advanced logistical routing system.

## Main Features

- **Historical Caller ID**: Automatic recognition of returning customers based on their phone number to proactively suggest usual orders and addresses right from the greeting.
- **Dialect Recognition**: Ability to understand local dialect ingredients or slang expressions (e.g., "col verde" for gorgonzola, "zukky").
- **Automatic Street Geocoding**: Autonomous resolution of local streets to their respective hamlets or zones (e.g., "Bovolone Centro", "Salizzole", "Oppeano") using a local database, without directly interrogating the user.
- **Routing Engine (VRPTW)**: Real-time optimization of delivery drivers' routes using Google OR-Tools. It handles dynamic travel times across zones (Inner, Adjacent, Critical Outskirts), thermal bag capacity constraints (pizza volume and maximum stops), and promised delivery times (Time Windows and the "hot pizzas" constraint).

## Technical Architecture

- **Database (SQLite)**: Permanent storage of orders (managing `PROVISIONAL` and `CONFIRMED` states) and customer records.
- **Data Models (Pydantic)**: Strict definition of entities such as `Zone`, `Customer`, `Pizza`, `Order`, and `Route` through type validation in `models.py`.
- **Logistics Engine (Google OR-Tools)**: Vehicle Routing Problem with Time Windows (VRPTW) solver integrated into `routing_engine.py` to approve or reject a requested delivery slot based on feasibility.
- **Semantics and Chatbot (Gemini 2.5 Flash)**: Conversational management using Function Calling in `test_chat.py` to seamlessly execute tools like geocoding or routing checks during the call.

## How to Run

The application is already installed in your isolated virtual environment. To start it:

1. **Activate the virtual environment (required for every new terminal):**
```bash
cd /Users/marcotamburini/Desktop/USF/PROJECTS/Pizzeria+Sources/Pizzeria
source .venv12/bin/activate
```
*(Your terminal prompt will display `(.venv12)`).*

2. **Run the server or tests:**
- To run the WebRTC voice test via browser: `python3 -m pizzeria.pipeline.agent`
- To run the Twilio WebSocket server: `python3 -m pizzeria.server.app`

## Complete Reinstallation (Troubleshooting)

If you ever need to completely reinstall the project from scratch (e.g., you delete the `.venv12` folder), the project requires **Python 3.12** and the **LLVM 20** compiler to properly build the audio dependencies on macOS.

Copy and paste this exact block of commands into your terminal:

```bash
cd /Users/marcotamburini/Desktop/USF/PROJECTS/Pizzeria+Sources/Pizzeria

# 1. Install Python 3.12 and the LLVM 20 compiler
brew install python@3.12 llvm@20

# 2. Create and activate the virtual environment
/usr/local/opt/python@3.12/bin/python3.12 -m venv .venv12
source .venv12/bin/activate

# 3. Point the compiler exactly where llvmlite expects it
export LLVM_CONFIG=/usr/local/opt/llvm@20/bin/llvm-config
export LLVM_DIR=/usr/local/opt/llvm@20/lib/cmake/llvm

# 4. Install llvmlite first, then the rest of the project
pip install --upgrade pip
pip install llvmlite
pip install -e ".[dev]"
```

Remember to copy your `.env.example` to `.env` and fill in your API keys before running the application.

## Project Structure

```text
Pizzeria/
├── Database/
│   ├── database.py         # SQLite connection management and queries (Orders/Customers CRUD).
│   ├── add_customer.py     # Utility script to add new customers manually.
│   ├── seed_customers.py   # Initial seeding of the database with demo customers.
│   ├── import_csv.py       # Import customer records from CSV.
│   ├── pizzeria.db         # The actual SQLite Database.
│   └── customers.csv       # Source file for the customer registry.
├── LLM_writing/
│   ├── routing_engine.py   # VRPTW logistical solver (OR-Tools) for driver routes.
│   ├── geocoding.py        # Mapping and resolution of street strings to macro-zones/hamlets.
│   ├── test_chat.py        # Interactive chatbot and Agent Loop utilizing Gemini and tools.
│   ├── interpreter.py      # Logical integration between LLM responses and the Backend.
│   └── models.py           # Pydantic models for schema validation of zones, orders, etc.
├── Testing/                # Directory containing various test scripts.
├── Call/                   # Files and logic related to voice call handling.
├── Output/                 # Generated data and runtime output.
└── VRPTW/                  # Standalone routing and travel time prototypes.
```
