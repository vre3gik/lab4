"""Telegram-бот для справочной информации о фондовом рынке."""

import logging
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from getpass import getpass

from services import Moex, ServiceError, Telegram, normalize_ticker
from settings import Settings

HELP = (
    "Инвестиции · данные Московской биржи\n\n"
    "Введите тикер (SBER, IMOEX) или название («Сбербанк»).\n"
    "/quote ТИКЕР — карточка инструмента\n"
    "/search НАЗВАНИЕ — результаты поиска\n"
    "/add ТИКЕР, /remove ТИКЕР — список наблюдения\n"
    "/watch — открыть сохранённые тикеры\n"
    "/settings — формат карточки\n"
    "/help — команды"
)
MENU = (
    (("Акция SBER", "quote:SBER"), ("Индекс IMOEX", "quote:IMOEX")),
    (("Наблюдение", "watch:"), ("Настройки", "settings:")),
)
MODE_BUTTONS = (
    (("Подробно", "mode:full"), ("Кратко", "mode:short")),
)


def dispatch(text):
    if not text:
        return "help", ""
    if not text.startswith("/"):
        is_ticker = re.fullmatch(r"[A-Za-z0-9._-]+", text)
        action = "quote" if is_ticker else "search"
        return action, text
    command, _, argument = text.partition(" ")
    return command[1:].split("@", 1)[0].lower(), argument.strip()


def format_quote(quote, detailed):
    instrument = quote.instrument
    kind = "Индекс" if instrument.board == "SNDX" else "Акция"
    title = f"{instrument.name} ({instrument.ticker}) · {kind}"
    if quote.value is None:
        value = "Значение недоступно"
    else:
        label = "Предыдущее значение" if quote.previous else "Значение"
        value = f"{label}: {quote.value:.2f} {quote.unit}"
    parts = [title, value]
    if detailed and quote.change is not None:
        parts.append(f"К предыдущему закрытию: {quote.change:+.2f}%")
    if detailed and quote.timestamp:
        parts.append(f"Метка времени ISS: {quote.timestamp}")
    parts.append("Московская биржа · данные могут поступать с задержкой")
    return "\n".join(parts)


class Bot:
    def __init__(self, telegram, moex, settings):
        self.telegram = telegram
        self.moex = moex
        self.settings = settings

    def handle(self, update):
        callback = update.get("callback_query")
        if callback:
            self.telegram.answer(callback["id"])
            message = callback.get("message", {})
            action, _, argument = callback.get("data", "").partition(":")
            user = callback.get("from", {})
        else:
            message = update.get("message", {})
            text = message.get("text")
            action, argument = dispatch(text.strip()) if text else ("help", "")
            user = message.get("from", {})

        chat = message.get("chat", {})
        if chat.get("type") != "private" or "id" not in user:
            return
        chat_id = chat["id"]
        try:
            text, buttons = self.respond(user["id"], action, argument)
        except ValueError as error:
            text, buttons = str(error), MENU
        except ServiceError:
            text = "Биржа не ответила. Повторите запрос позже."
            buttons = MENU
        except sqlite3.Error:
            logging.warning("Не удалось прочитать или сохранить настройки.")
            text = "Не удалось открыть настройки. Повторите позже."
            buttons = ()
        self.telegram.send(chat_id, text, buttons)

    def respond(self, user_id, action, argument):
        if action in {"start", "help"}:
            return HELP, MENU
        if action == "quote":
            quote = self.moex.quote(argument)
            ticker = quote.instrument.ticker
            buttons = ((("Добавить в наблюдение", f"add:{ticker}"),),)
            detailed = self.settings.detailed(user_id)
            return format_quote(quote, detailed), buttons
        if action == "search":
            results = self.moex.search(argument)
            if not results:
                return "Подходящие акции и индексы не найдены.", MENU
            buttons = tuple(
                ((f"{item.ticker} · {item.name}", f"quote:{item.ticker}"),)
                for item in results
            )
            return "Выберите инструмент Московской биржи.", buttons
        if action in {"add", "remove"}:
            return self.edit_watchlist(user_id, action, argument)
        if action == "watch":
            tickers = self.settings.watchlist(user_id)
            buttons = tuple(
                ((ticker, f"quote:{ticker}"),) for ticker in tickers
            )
            return ("Список наблюдения" if tickers else "Список пока пуст.",
                    buttons or MENU)
        if action == "mode" and argument in {"full", "short"}:
            self.settings.set_mode(user_id, argument == "full")
            action = "settings"
        if action == "settings":
            detailed = self.settings.detailed(user_id)
            mode = "подробный" if detailed else "краткий"
            return f"Формат карточки: {mode}.", MODE_BUTTONS
        return "Команда не распознана. Используйте /help.", MENU

    def edit_watchlist(self, user_id, action, argument):
        ticker = normalize_ticker(argument)
        if action == "add":
            self.moex.quote(ticker)
            self.settings.add(user_id, ticker)
            return f"{ticker} в списке наблюдения.", MENU
        if self.settings.remove(user_id, ticker):
            return f"{ticker} удалён из списка наблюдения.", MENU
        return f"{ticker} отсутствует в списке наблюдения.", MENU


def run(bot):
    offset = 0
    while True:
        try:
            for update in bot.telegram.poll(offset):
                try:
                    logging.info("Получено обновление Telegram.")
                    bot.handle(update)
                except ServiceError as error:
                    if error.status not in {400, 403}:
                        raise
                    logging.warning("Telegram отклонил ответ для обновления.")
                offset = update["update_id"] + 1
        except ServiceError as error:
            if error.status in {401, 404, 409}:
                errors = {
                    401: "Проверьте токен Telegram.",
                    404: "Проверьте токен Telegram.",
                    409: "Остановите другой экземпляр бота или webhook.",
                }
                raise SystemExit(errors[error.status]) from None
            delay = error.retry_after
            delay = delay if type(delay) is int and delay > 0 else 3
            logging.warning("Сбой Telegram. Повтор через %s с.", delay)
            time.sleep(delay)


def read_token():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        if not sys.stdin.isatty():
            raise SystemExit(
                "Откройте вкладку Terminal в PyCharm и выполните "
                "python bot.py. Для кнопки Run задайте "
                "TELEGRAM_BOT_TOKEN в настройках запуска."
            )
        token = getpass("Вставьте токен BotFather и нажмите Enter: ").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise SystemExit("Задайте действительный токен BotFather.")
    return token


def verify_connection(telegram):
    print("Проверяю подключение к Telegram…", flush=True)
    try:
        identity = telegram.call("getMe")
        if not isinstance(identity, dict) or not identity.get("username"):
            raise ServiceError()
        webhook = telegram.call("getWebhookInfo")
        if not isinstance(webhook, dict):
            raise ServiceError()
    except ServiceError as error:
        if error.status in {401, 404}:
            raise SystemExit("Telegram отклонил токен BotFather.") from None
        suffix = f" (HTTP {error.status})" if error.status else ""
        raise SystemExit(
            f"Не удалось подключиться к api.telegram.org{suffix}."
        ) from None
    if webhook.get("url"):
        raise SystemExit(
            "У бота настроен webhook. Отключите его в прежней "
            "конфигурации, чтобы запустить опрос из PyCharm."
        )
    return identity["username"]


def main():
    token = read_token()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    path = Path(__file__).with_name("settings.sqlite3")
    try:
        telegram = Telegram(token)
        username = verify_connection(telegram)
        bot = Bot(telegram, Moex(), Settings(path))
    except sqlite3.Error:
        raise SystemExit("Не удалось открыть базу настроек.") from None
    except KeyboardInterrupt:
        print("Бот остановлен.")
        return
    print(f"Бот @{username} подключён. Отправьте /start в личном чате.",
          flush=True)
    try:
        run(bot)
    except KeyboardInterrupt:
        print("Бот остановлен.")


if __name__ == "__main__":
    main()
