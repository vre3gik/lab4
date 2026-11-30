"""Проверки маршрутов, внешних ответов и постоянства настроек."""

import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from bot import Bot, dispatch, format_quote
from services import Moex, ServiceError, Telegram, UnknownTicker
from settings import Settings


def table(columns, *records):
    return {"columns": columns.split(), "data": list(records)}


def message(user, text, chat_type="private"):
    return {
        "message": {
            "from": {"id": user},
            "chat": {"id": user, "type": chat_type},
            "text": text,
        },
    }


class MarketTests(unittest.TestCase):
    def test_share_quote_uses_trade_when_available(self):
        payload = {
            "securities": table("SHORTNAME PREVPRICE CURRENCYID",
                                ["Сбербанк", 249.5, "SUR"]),
            "marketdata": table("LAST LASTTOPREVPRICE UPDATETIME",
                                [251.25, 0.7, "15:01:00"]),
        }
        quote = Moex(lambda url: payload).quote(" sber ")
        self.assertEqual(quote.value, 251.25)
        self.assertEqual(quote.unit, "RUB")
        self.assertFalse(quote.previous)
        self.assertIn("+0.70%", format_quote(quote, True))
        self.assertNotIn("+0.70%", format_quote(quote, False))

    def test_index_falls_back_to_previous_level(self):
        def request(url):
            if "/shares/" in url:
                raise ServiceError(404)
            self.assertIn("/SNDX/securities/IMOEX.json", url)
            return {
                "securities": table("NAME PREVVALUE PREVDATE",
                                    ["Индекс МосБиржи", 3100.0, "2024-01-01"]),
                "marketdata": table("CURRENTVALUE", [None]),
            }

        quote = Moex(request).quote("IMOEX")
        self.assertEqual(quote.unit, "п.")
        self.assertTrue(quote.previous)
        message = format_quote(quote, True)
        self.assertIn("Предыдущее значение: 3100.00", message)

    def test_index_uses_current_level(self):
        def request(url):
            if "/shares/" in url:
                return {"securities": table("SECID")}
            return {
                "securities": table("NAME", ["Индекс МосБиржи"]),
                "marketdata": table("CURRENTVALUE SYSTIME",
                                    [3050.4, "2024-01-02 15:00:00"]),
            }

        quote = Moex(request).quote("IMOEX")
        self.assertFalse(quote.previous)
        self.assertEqual(quote.value, 3050.4)

    def test_unknown_and_invalid_tickers(self):
        def request(url):
            return {"securities": table("SECID")}

        market = Moex(request)
        with self.assertRaises(UnknownTicker):
            market.quote("UNKNOWN")
        with self.assertRaisesRegex(ValueError, "Введите тикер"):
            market.quote("../")

    def test_search_encodes_query_and_filters_boards(self):
        def request(url):
            query = parse_qs(urlparse(url).query)
            self.assertEqual(query["q"], ["Сбербанк"])
            return {"securities": table(
                "secid shortname primary_boardid",
                ["SBER", "Сбербанк", "TQBR"],
                ["OBL", "Облигация", "TQOB"],
            )}

        result = Moex(request).search(" Сбербанк ")
        self.assertEqual([item.ticker for item in result], ["SBER"])

    def test_malformed_response_becomes_service_error(self):
        with self.assertRaises(ServiceError):
            Moex(lambda url: {}).quote("SBER")


class TelegramTests(unittest.TestCase):
    def test_transport_offset_and_keyboard(self):
        calls = []

        def request(url, payload, timeout):
            calls.append((url, payload, timeout))
            return {"ok": True, "result": []}

        telegram = Telegram("test", request)
        self.assertEqual(telegram.poll(42), [])
        telegram.send(1, "Тест", ((("Кнопка", "quote:SBER"),),))
        telegram.answer("1")
        self.assertEqual(calls[0][1]["offset"], 42)
        self.assertEqual(calls[0][1]["timeout"], 25)
        button = calls[1][1]["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(button["callback_data"], "quote:SBER")
        self.assertEqual(calls[2][1]["callback_query_id"], "1")

    def test_non_success_envelope(self):
        telegram = Telegram("test", lambda *args, **kwargs: {"ok": False})
        with self.assertRaises(ServiceError):
            telegram.poll(0)


class BotTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "test.sqlite3"
        self.settings = Settings(self.path)
        self.calls = []

        def request(url, payload, timeout):
            self.calls.append((url.rsplit("/", 1)[-1], payload))
            return {"ok": True}

        self.telegram = Telegram("test", request)

    def test_command_plain_text_and_bot_suffix(self):
        self.assertEqual(dispatch("SBER"), ("quote", "SBER"))
        self.assertEqual(dispatch("Сбербанк"), ("search", "Сбербанк"))
        self.assertEqual(dispatch("/quote@Demo SBER"), ("quote", "SBER"))

    def test_callback_changes_persistent_mode(self):
        bot = Bot(self.telegram, Moex(), self.settings)
        bot.handle({"callback_query": {
            "id": "button",
            "from": {"id": 5},
            "message": {"chat": {"id": 5, "type": "private"}},
            "data": "mode:short",
        }})
        self.assertEqual(self.calls[0][0], "answerCallbackQuery")
        self.assertIn("краткий", self.calls[1][1]["text"])
        reopened = Settings(self.path)
        self.assertFalse(reopened.detailed(5))
        self.assertTrue(reopened.detailed(6))

    def test_watchlist_separates_users_and_deduplicates(self):
        self.settings.add(11, "SBER")
        self.settings.add(11, "SBER")
        self.settings.add(12, "IMOEX")
        reopened = Settings(self.path)
        self.assertEqual(reopened.watchlist(11), ("SBER",))
        self.assertEqual(reopened.watchlist(12), ("IMOEX",))
        self.assertTrue(reopened.remove(11, "SBER"))
        self.assertFalse(reopened.remove(11, "SBER"))

    def test_market_failure_produces_readable_response(self):
        def request(url):
            raise ServiceError()

        bot = Bot(self.telegram, Moex(request), self.settings)
        bot.handle(message(8, "/quote SBER"))
        self.assertIn("Биржа не ответила", self.calls[0][1]["text"])

    def test_private_chat_only(self):
        bot = Bot(self.telegram, Moex(), self.settings)
        bot.handle(message(8, "/start", "group"))
        self.assertEqual(self.calls, [])
        bot.handle(message(8, "/start"))
        self.assertIn("inline_keyboard", self.calls[0][1]["reply_markup"])


if __name__ == "__main__":
    unittest.main()
