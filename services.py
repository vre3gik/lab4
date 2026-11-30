"""Доступ к публичному ISS и Telegram Bot API."""

import json
import math
import re
import ssl
from dataclasses import dataclass
from functools import lru_cache
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import (
    HTTPRedirectHandler, HTTPSHandler, Request, build_opener, urlopen,
)


ISS = "https://iss.moex.com/iss"
ISS_CA_PEM = """-----BEGIN CERTIFICATE-----
MIIFwjCCA6qgAwIBAgICEAAwDQYJKoZIhvcNAQELBQAwcDELMAkGA1UEBhMCUlUx
PzA9BgNVBAoMNlRoZSBNaW5pc3RyeSBvZiBEaWdpdGFsIERldmVsb3BtZW50IGFu
ZCBDb21tdW5pY2F0aW9uczEgMB4GA1UEAwwXUnVzc2lhbiBUcnVzdGVkIFJvb3Qg
Q0EwHhcNMjIwMzAxMjEwNDE1WhcNMzIwMjI3MjEwNDE1WjBwMQswCQYDVQQGEwJS
VTE/MD0GA1UECgw2VGhlIE1pbmlzdHJ5IG9mIERpZ2l0YWwgRGV2ZWxvcG1lbnQg
YW5kIENvbW11bmljYXRpb25zMSAwHgYDVQQDDBdSdXNzaWFuIFRydXN0ZWQgUm9v
dCBDQTCCAiIwDQYJKoZIhvcNAQEBBQADggIPADCCAgoCggIBAMfFOZ8pUAL3+r2n
qqE0Zp52selXsKGFYoG0GM5bwz1bSFtCt+AZQMhkWQheI3poZAToYJu69pHLKS6Q
XBiwBC1cvzYmUYKMYZC7jE5YhEU2bSL0mX7NaMxMDmH2/NwuOVRj8OImVa5s1F4U
zn4Kv3PFlDBjjSjXKVY9kmjUBsXQrIHeaqmUIsPIlNWUnimXS0I0abExqkbdrXbX
YwCOXhOO2pDUx3ckmJlCMUGacUTnylyQW2VsJIyIGA8V0xzdaeUXg0VZ6ZmNUr5Y
Ber/EAOLPb8NYpsAhJe2mXjMB/J9HNsoFMBFJ0lLOT/+dQvjbdRZoOT8eqJpWnVD
U+QL/qEZnz57N88OWM3rabJkRNdU/Z7x5SFIM9FrqtN8xewsiBWBI0K6XFuOBOTD
4V08o4TzJ8+Ccq5XlCUW2L48pZNCYuBDfBh7FxkB7qDgGDiaftEkZZfApRg2E+M9
G8wkNKTPLDc4wH0FDTijhgxR3Y4PiS1HL2Zhw7bD3CbslmEGgfnnZojNkJtcLeBH
BLa52/dSwNU4WWLubaYSiAmA9IUMX1/RpfpxOxd4Ykmhz97oFbUaDJFipIggx5sX
ePAlkTdWnv+RWBxlJwMQ25oEHmRguNYf4Zr/Rxr9cS93Y+mdXIZaBEE0KS2iLRqa
OiWBki9IMQU4phqPOBAaG7A+eP8PAgMBAAGjZjBkMB0GA1UdDgQWBBTh0YHlzlpf
BKrS6badZrHF+qwshzAfBgNVHSMEGDAWgBTh0YHlzlpfBKrS6badZrHF+qwshzAS
BgNVHRMBAf8ECDAGAQH/AgEEMA4GA1UdDwEB/wQEAwIBhjANBgkqhkiG9w0BAQsF
AAOCAgEAALIY1wkilt/urfEVM5vKzr6utOeDWCUczmWX/RX4ljpRdgF+5fAIS4vH
tmXkqpSCOVeWUrJV9QvZn6L227ZwuE15cWi8DCDal3Ue90WgAJJZMfTshN4OI8cq
W9E4EG9wglbEtMnObHlms8F3CHmrw3k6KmUkWGoa+/ENmcVl68u/cMRl1JbW2bM+
/3A+SAg2c6iPDlehczKx2oa95QW0SkPPWGuNA/CE8CpyANIhu9XFrj3RQ3EqeRcS
AQQod1RNuHpfETLU/A2gMmvn/w/sx7TB3W5BPs6rprOA37tutPq9u6FTZOcG1Oqj
C/B7yTqgI7rbyvox7DEXoX7rIiEqyNNUguTk/u3SZ4VXE2kmxdmSh3TQvybfbnXV
4JbCZVaqiZraqc7oZMnRoWrXRG3ztbnbes/9qhRGI7PqXqeKJBztxRTEVj8ONs1d
WN5szTwaPIvhkhO3CO5ErU2rVdUr89wKpNXbBODFKRtgxUT70YpmJ46VVaqdAhOZ
D9EUUn4YaeLaS8AjSF/h7UkjOibNc4qVDiPP+rkehFWM66PVnP1Msh93tc+taIfC
EYVMxjh8zNbFuoc7fzvvrFILLe7ifvEIUqSVIC/AzplM/Jxw7buXFeGP1qVCBEHq
391d/9RAfaZ12zkwFsl+IKwE/OZxW8AHa9i1p4GO0YSNuczzEm4=
-----END CERTIFICATE-----
"""
BOARDS = {"TQBR": "shares", "SNDX": "index"}
TICKER = re.compile(r"[A-Z0-9][A-Z0-9._-]{0,19}", re.ASCII)


class ServiceError(Exception):
    """Сетевой сбой или некорректный ответ внешнего API."""

    def __init__(self, status=None, retry_after=0):
        super().__init__("Внешний сервис недоступен.")
        self.status = status
        self.retry_after = retry_after


class UnknownTicker(ValueError):
    """Тикер отсутствует на поддерживаемых режимах торгов."""


def request_json(url, payload=None, timeout=12, *, open_request=urlopen):
    """Получить JSON и исключить адрес с токеном из сообщения."""
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"User-Agent": "Lab4-Investments/1.0"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(url, data=body, headers=headers)
    try:
        with open_request(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        delay = 0
        try:
            details = json.load(error)
            delay = details["parameters"]["retry_after"]
        except (ValueError, OSError, KeyError, TypeError):
            pass
        finally:
            error.close()
        raise ServiceError(error.code, delay) from None
    except (URLError, OSError, ValueError):
        raise ServiceError() from None


class IssRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        if not url.startswith(f"{ISS}/"):
            return None
        return super().redirect_request(
            request, response, code, message, headers, url,
        )


@lru_cache(maxsize=1)
def iss_opener():
    # Корень НУЦ Госуслуг применяется только для запросов к ИСС.
    context = ssl.create_default_context()
    context.load_verify_locations(cadata=ISS_CA_PEM)
    return build_opener(IssRedirectHandler(), HTTPSHandler(context=context))


def request_iss(url):
    try:
        opener = iss_opener()
    except OSError:
        raise ServiceError() from None
    return request_json(url, open_request=opener.open)


def normalize_ticker(value):
    ticker = value.strip().upper()
    if not TICKER.fullmatch(ticker):
        raise ValueError("Введите тикер, например SBER или IMOEX.")
    return ticker


def rows(payload, section):
    """Преобразовать таблицу ISS из массивов столбцов и строк."""
    try:
        table = payload[section]
        return [dict(zip(table["columns"], row)) for row in table["data"]]
    except (KeyError, TypeError):
        raise ServiceError() from None


def numeric(row, *keys):
    for key in keys:
        value = row.get(key)
        if type(value) in (int, float) and math.isfinite(value):
            return value
    return None


@dataclass(frozen=True)
class Instrument:
    ticker: str
    name: str
    board: str


@dataclass(frozen=True)
class Quote:
    instrument: Instrument
    value: float | None
    unit: str
    change: float | None
    timestamp: str | None
    previous: bool


class Moex:
    def __init__(self, request=request_iss):
        self.request = request

    def search(self, query):
        query = query.strip()
        if not 2 <= len(query) <= 50:
            raise ValueError("Введите от 2 до 50 символов для поиска.")
        params = urlencode({
            "q": query,
            "limit": 50,
            "iss.meta": "off",
            "iss.only": "securities",
        })
        result = self.request(f"{ISS}/securities.json?{params}")
        found = {}
        for row in rows(result, "securities"):
            board = row.get("primary_boardid")
            ticker = row.get("secid")
            if board in BOARDS and isinstance(ticker, str):
                found[ticker] = Instrument(
                    ticker, row.get("shortname") or ticker, board,
                )
        return tuple(found.values())[:6]

    def quote(self, raw_ticker):
        ticker = normalize_ticker(raw_ticker)
        for board, market in BOARDS.items():
            part = (
                f"engines/stock/markets/{market}/boards/{board}"
                f"/securities/{ticker}.json"
            )
            params = "iss.meta=off&iss.only=securities,marketdata"
            try:
                data = self.request(f"{ISS}/{part}?{params}")
            except ServiceError as error:
                if error.status == 404:
                    continue
                raise
            instruments = rows(data, "securities")
            if instruments:
                market_rows = rows(data, "marketdata")
                current = market_rows[0] if market_rows else {}
                return self._quote(ticker, board, instruments[0], current)
        raise UnknownTicker("Тикер не найден среди акций и индексов.")

    @staticmethod
    def _quote(ticker, board, security, current):
        is_index = board == "SNDX"
        instrument = Instrument(
            ticker,
            security.get("SHORTNAME") or security.get("NAME") or ticker,
            board,
        )
        value = numeric(current, "CURRENTVALUE" if is_index else "LAST")
        change = numeric(current, "LASTCHANGEPRCNT", "LASTTOPREVPRICE")
        unit = "п." if is_index else (security.get("CURRENCYID") or "RUB")
        if unit == "SUR":
            unit = "RUB"

        # Отдельная подпись отличает предыдущий уровень от текущего.
        previous = value is None
        if previous:
            value = numeric(security, "PREVVALUE", "PREVPRICE")
            timestamp = security.get("PREVDATE")
            change = None
        else:
            timestamp = current.get("SYSTIME")
            timestamp = timestamp or current.get("UPDATETIME")
        return Quote(instrument, value, unit, change, timestamp, previous)


class Telegram:
    def __init__(self, token, request=request_json):
        self.token = token
        self.request = request

    def call(self, method, **payload):
        url = f"https://api.telegram.org/bot{self.token}/{method}"
        response = self.request(url, payload, timeout=40)
        if not isinstance(response, dict) or not response.get("ok"):
            raise ServiceError()
        return response.get("result")

    def poll(self, offset):
        updates = self.call(
            "getUpdates", offset=offset, timeout=25,
            allowed_updates=["message", "callback_query"],
        )
        if not isinstance(updates, list):
            raise ServiceError()
        return updates

    def send(self, chat_id, text, buttons=()):
        payload = {"chat_id": chat_id, "text": text}
        if buttons:
            payload["reply_markup"] = {
                "inline_keyboard": [
                    [{"text": title, "callback_data": action}
                     for title, action in row]
                    for row in buttons
                ],
            }
        return self.call("sendMessage", **payload)

    def answer(self, callback_id):
        self.call("answerCallbackQuery", callback_query_id=callback_id)
