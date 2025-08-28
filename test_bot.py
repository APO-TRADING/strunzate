import unittest
import asyncio
import json
from unittest.mock import patch, MagicMock, AsyncMock

# Importa la classe del bot dal file principale
from trading_bot import TradingBot, TARGET_EPIC, BASE_URL

class AsyncTest(unittest.TestCase):
    def run(self, result=None):
        # Esegue il test all'interno di un event loop asyncio
        loop = asyncio.get_event_loop()
        loop.run_until_complete(self.async_run(result))

    async def async_run(self, result=None):
        super().run(result)

class TestTradingBot(AsyncTest):

    def setUp(self):
        """Prepara l'ambiente per ogni test."""
        self.bot = TradingBot()

    @patch('trading_bot.asyncio.sleep', new_callable=AsyncMock)
    @patch('trading_bot.websockets.connect', new_callable=AsyncMock)
    @patch('trading_bot.requests.Session')
    async def test_full_trading_cycle(self, mock_session_cls, mock_ws_connect, mock_sleep):
        """
        Testa un intero ciclo di trading: connessione, apertura, conferma, monitoraggio e chiusura.
        Tutte le chiamate di rete sono simulate (mocked).
        """
        # --- Configurazione dei Mock (simuliamo le risposte dell'API) ---

        # 1. Mock della sessione REST
        mock_session = mock_session_cls.return_value

        # Mock per _create_session (POST /session)
        mock_session_response = MagicMock()
        mock_session_response.status_code = 200
        mock_session_response.headers = {
            "CST": "mock_cst_token",
            "X-SECURITY-TOKEN": "mock_security_token"
        }
        mock_session_response.json.return_value = {
            "accounts": [{"accountId": "mock_account_123", "accountName": "DEMO-USD"}]
        }

        # Mock per _open_position (POST /positions)
        mock_open_response = MagicMock()
        mock_open_response.status_code = 200
        mock_open_response.json.return_value = {"dealReference": "mock_deal_ref_123"}

        # L'ordine delle chiamate POST è: sessione, poi posizione
        mock_session.post.side_effect = [mock_session_response, mock_open_response]

        # Mock per _confirm_deal (GET /confirms/{ref})
        mock_confirm_response = MagicMock()
        mock_confirm_response.status_code = 200
        mock_confirm_response.json.return_value = {
            "dealStatus": "ACCEPTED",
            "status": "OPEN",
            "dealId": "mock_deal_id_456",
            "level": 1.1000, # Prezzo di apertura simulato
        }
        mock_session.get.return_value = mock_confirm_response

        # Mock per _close_position (DELETE /positions/{id})
        mock_close_response = MagicMock()
        mock_close_response.status_code = 200
        mock_close_response.json.return_value = {"dealReference": "mock_close_ref_789"}
        mock_session.delete.return_value = mock_close_response

        # 2. Mock del WebSocket
        mock_websocket = mock_ws_connect.return_value.__aenter__.return_value
        open_price = 1.1000
        profit_price = open_price + 0.0002
        simulated_messages = [
            json.dumps({"destination": "marketData.subscribe", "status": "OK"}),
            json.dumps({"destination": "quote", "payload": {"epic": TARGET_EPIC, "bid": open_price - 0.0001}}),
            json.dumps({"destination": "quote", "payload": {"epic": TARGET_EPIC, "bid": profit_price}}),
        ]
        mock_websocket.__aiter__.return_value = simulated_messages

        # --- Esecuzione del Test ---
        await self.bot.run()

        # --- Asserzioni (verifichiamo che il bot si sia comportato come previsto) ---

        # Verifica che la sessione sia stata creata
        self.assertEqual(self.bot.cst, "mock_cst_token")

        # Verifica la chiamata per aprire la posizione
        open_call_args = mock_session.post.call_args_list[1] # La seconda chiamata POST
        self.assertEqual(open_call_args.args[0], f"{BASE_URL}/positions")
        self.assertIn("'epic': 'EURUSD'", str(open_call_args.kwargs['json']))

        # Verifica che la conferma sia stata chiamata
        mock_session.get.assert_called_once_with(f"{BASE_URL}/confirms/mock_deal_ref_123")

        # Verifica che il websocket si sia connesso e abbia inviato la sottoscrizione
        mock_ws_connect.assert_called_once()
        mock_websocket.send.assert_called_once()

        # **La verifica più importante**: controlla che la posizione sia stata chiusa
        mock_session.delete.assert_called_once_with(f"{BASE_URL}/positions/mock_deal_id_456")

        # Verifica che il bot abbia atteso alla fine del ciclo
        mock_sleep.assert_called_once()


if __name__ == '__main__':
    unittest.main()
