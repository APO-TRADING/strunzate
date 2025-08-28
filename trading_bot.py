"""
Bot di trading per Capital.com

Questo bot implementa una strategia di scalping:
1. Si connette all'API di Capital.com (usando l'ambiente DEMO).
2. Apre una posizione LONG su un asset specificato.
3. Monitora il prezzo in tempo reale tramite WebSocket.
4. Chiude la posizione non appena rileva un profitto.
5. Include una gestione base dello stop-loss e degli errori.

ATTENZIONE: QUESTO È UN ESEMPIO DIDATTICO. L'USO CON DENARO REALE È A PROPRIO RISCHIO.
"""

import os
import time
import json
import logging
import requests
import asyncio
import websockets

# --- Librerie da installare ---
# pip install requests websockets

# --- Configurazione Iniziale ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Le credenziali andranno caricate in modo sicuro (es. variabili d'ambiente)
# NON INSERIRE MAI LE CREDENZIALI DIRETTAMENTE NEL CODICE.
API_KEY = os.getenv("CAPITAL_API_KEY", "YOUR_API_KEY_HERE")
IDENTIFIER = os.getenv("CAPITAL_IDENTIFIER", "YOUR_LOGIN_EMAIL_HERE")
PASSWORD = os.getenv("CAPITAL_PASSWORD", "YOUR_API_PASSWORD_HERE")

# URL dell'API (usiamo il demo per lo sviluppo)
BASE_URL = "https://demo-api-capital.backend-capital.com/api/v1"
WEBSOCKET_URL = "wss://api-streaming-capital.backend-capital.com/connect"

# Asset da tradare (esempio)
TARGET_EPIC = "EURUSD"
PROFIT_THRESHOLD_PIP = 0.0001 # Esempio: 1 pip per EURUSD

class TradingBot:
    def __init__(self):
        self.cst = None
        self.x_security_token = None
        self.session = requests.Session() # Usiamo una sessione per mantenere i token
        self.session.headers.update({"X-CAP-API-KEY": API_KEY})

    def _create_session(self):
        """Crea una nuova sessione di trading e ottiene i token di sicurezza."""
        logging.info("Creazione della sessione...")
        payload = {
            "identifier": IDENTIFIER,
            "password": PASSWORD,
            "encryptedPassword": False
        }

        try:
            response = self.session.post(f"{BASE_URL}/session", json=payload)
            response.raise_for_status()  # Lancia un'eccezione per errori HTTP (es. 4xx, 5xx)

            headers = response.headers
            self.cst = headers.get("CST")
            self.x_security_token = headers.get("X-SECURITY-TOKEN")

            if not self.cst or not self.x_security_token:
                logging.error("Errore: CST o X-SECURITY-TOKEN non trovati negli header della risposta.")
                logging.error(f"Risposta ricevuta: {response.text}")
                return False

            # Aggiorna gli header della sessione per le prossime richieste
            self.session.headers.update({
                "CST": self.cst,
                "X-SECURITY-TOKEN": self.x_security_token
            })

            logging.info("Sessione creata con successo.")
            account_info = response.json().get('accounts', [{}])[0]
            logging.info(f"Connesso all'account: {account_info.get('accountId')} ({account_info.get('accountName')})")
            return True

        except requests.exceptions.RequestException as e:
            logging.error(f"Errore durante la creazione della sessione: {e}")
            if e.response:
                logging.error(f"Dettagli dell'errore: {e.response.status_code} - {e.response.text}")
            return False

    async def run(self):
        """ Ciclo principale del bot """
        logging.info("Avvio del bot di trading...")
        if not self._create_session():
            logging.error("Impossibile avviare il bot senza una sessione valida. Uscita.")
            return

        logging.info("--- Inizio ciclo di trading ---")

        # 1. Aprire la posizione
        deal_ref = self._open_position(epic=TARGET_EPIC, size=1, stop_distance=10)
        if not deal_ref:
            logging.error("Fallimento apertura posizione. Riprovo tra 60 secondi.")
            await asyncio.sleep(60)
            return

        # 2. Confermare la posizione
        deal_id, open_price = self._confirm_deal(deal_ref)
        if not deal_id:
            logging.error("Fallimento conferma posizione. Ciclo interrotto.")
            return

        # 3. Monitorare e chiudere la posizione
        await self._monitor_and_close(deal_id, open_price)

        logging.info("--- Fine ciclo di trading ---")
        # Qui si potrebbe aggiungere una pausa prima di ricominciare
        await asyncio.sleep(10)

    def _open_position(self, epic: str, size: float, direction: str = "BUY", stop_distance: float = 10.0):
        """Apre una nuova posizione di trading."""
        logging.info(f"Tentativo di aprire una posizione {direction} su {epic} di dimensione {size}.")
        payload = {
            "epic": epic,
            "direction": direction,
            "size": size,
            "guaranteedStop": False, # Lo stop loss non è garantito
            "stopDistance": stop_distance
        }
        try:
            response = self.session.post(f"{BASE_URL}/positions", json=payload)
            response.raise_for_status()
            data = response.json()
            deal_reference = data.get("dealReference")
            if not deal_reference:
                logging.error(f"Apertura posizione fallita: 'dealReference' non trovato nella risposta. {data}")
                return None

            logging.info(f"Richiesta di apertura posizione inviata. Deal Reference: {deal_reference}")
            return deal_reference
        except requests.exceptions.RequestException as e:
            logging.error(f"Errore durante l'apertura della posizione: {e}")
            if e.response:
                logging.error(f"Dettagli dell'errore: {e.response.status_code} - {e.response.text}")
            return None

    def _confirm_deal(self, deal_reference: str):
        """Conferma lo stato di una posizione e ne restituisce il dealId."""
        logging.info(f"Conferma dello stato per il deal reference: {deal_reference}")
        for _ in range(5): # Tenta per 5 volte (circa 10 secondi)
            try:
                response = self.session.get(f"{BASE_URL}/confirms/{deal_reference}")
                response.raise_for_status()
                data = response.json()

                if data.get("dealStatus") == "ACCEPTED" and data.get("status") == "OPEN":
                    deal_id = data.get("dealId")
                    level = data.get("level")
                    logging.info(f"Posizione confermata e aperta! Deal ID: {deal_id}, Prezzo di apertura: {level}")
                    return deal_id, level

                logging.info(f"Stato del deal non ancora 'OPEN'/'ACCEPTED'. Stato attuale: {data.get('status')}. Riprovo...")
                time.sleep(2)
            except requests.exceptions.RequestException as e:
                logging.error(f"Errore durante la conferma del deal: {e}")
                return None, None

        logging.error("Timeout: Impossibile confermare l'apertura della posizione.")
        return None, None

    def _close_position(self, deal_id: str):
        """Chiude una posizione di trading aperta."""
        logging.info(f"Tentativo di chiudere la posizione con Deal ID: {deal_id}")
        try:
            response = self.session.delete(f"{BASE_URL}/positions/{deal_id}")
            response.raise_for_status()
            data = response.json()
            deal_ref = data.get("dealReference")
            logging.info(f"Richiesta di chiusura posizione inviata con successo. Deal Reference: {deal_ref}")
            return True
        except requests.exceptions.RequestException as e:
            logging.error(f"Errore durante la chiusura della posizione {deal_id}: {e}")
            if e.response:
                logging.error(f"Dettagli dell'errore: {e.response.status_code} - {e.response.text}")
            return False

    async def _monitor_and_close(self, deal_id: str, open_price: float):
        """Si connette al WebSocket, monitora il prezzo e chiude la posizione in profitto."""
        logging.info(f"Inizio monitoraggio per Deal ID: {deal_id} (prezzo apertura: {open_price})")

        uri = WEBSOCKET_URL
        try:
            async with websockets.connect(uri) as websocket:
                # Messaggio di sottoscrizione
                subscribe_message = {
                    "destination": "marketData.subscribe",
                    "correlationId": "1",
                    "cst": self.cst,
                    "securityToken": self.x_security_token,
                    "payload": {
                        "epics": [TARGET_EPIC]
                    }
                }
                await websocket.send(json.dumps(subscribe_message))
                logging.info(f"Sottoscrizione a {TARGET_EPIC} inviata.")

                # Loop di ascolto dei messaggi
                async for message in websocket:
                    data = json.loads(message)
                    if data.get('destination') == 'quote':
                        current_bid = data['payload'].get('bid')
                        if current_bid:
                            logging.info(f"Prezzo attuale ({TARGET_EPIC}): Bid={current_bid}, Target > {open_price + PROFIT_THRESHOLD_PIP}")

                            # Logica di chiusura
                            if current_bid > open_price + PROFIT_THRESHOLD_PIP:
                                logging.info(f"Profitto raggiunto! Prezzo attuale: {current_bid}. Chiudo la posizione.")
                                if self._close_position(deal_id):
                                    logging.info("Posizione chiusa con successo.")
                                    break # Esci dal loop di monitoraggio
                                else:
                                    logging.error("Fallimento chiusura posizione. Interrompo monitoraggio.")
                                    break # Esci comunque per evitare loop infiniti
                    elif data.get('destination') == 'marketData.subscribe':
                        logging.info(f"Conferma sottoscrizione ricevuta: {data}")

        except Exception as e:
            logging.error(f"Errore durante la connessione WebSocket o il monitoraggio: {e}", exc_info=True)


def main():
    """ Funzione principale per avviare il bot """
    bot = TradingBot()
    try:
        # Poiché useremo asyncio per i websockets, avviamo il loop degli eventi
        # Il bot girerà in un ciclo infinito finché non viene interrotto
        while True:
            asyncio.run(bot.run())
    except KeyboardInterrupt:
        logging.info("Bot fermato manualmente.")
    except Exception as e:
        logging.error(f"Errore critico non gestito: {e}", exc_info=True)

if __name__ == "__main__":
    main()
