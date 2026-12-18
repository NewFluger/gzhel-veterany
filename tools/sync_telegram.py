#!/usr/bin/env python3
"""Забирает объявления о мероприятиях из Telegram-бота и сохраняет их для сайта.

Что делает:
  • читает новые сообщения бота (getUpdates);
  • первое сообщение от владельца назначает его администратором объявлений;
  • текст (и подпись к фото) + фотографии сохраняет в announcements.json и папку announcements/;
  • команды: /list — список объявлений, /delete ID — удалить объявление;
  • подтверждение присылает ответным сообщением в Telegram.

Запускается автоматически из GitHub Actions (см. .github/workflows/telegram-announcements.yml).
Нужны переменные окружения: TELEGRAM_BOT_TOKEN (обязательно), TELEGRAM_ADMIN_ID (необязательно).
Используется только стандартная библиотека Python 3.8+.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API_BASE = "https://api.telegram.org"
STATE_FILE = os.environ.get("ANNOUNCE_STATE", "announcements.json")
IMG_DIR = "announcements"
MAX_ITEMS = 30
TITLE_LEN = 90


def api(token, method, params=None, timeout=40):
    url = API_BASE + "/bot" + token + "/" + method
    data = None
    if params is not None:
        data = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send(token, chat_id, text):
    try:
        api(token, "sendMessage", {"chat_id": chat_id, "text": text})
    except Exception as exc:  # ответ не критичен для публикации
        print("sendMessage error:", exc)


def make_title(text):
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line[:TITLE_LEN] + ("…" if len(line) > TITLE_LEN else "")
    return ""


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                state = json.load(f)
            if isinstance(state, dict):
                state.setdefault("items", [])
                state.setdefault("last_update_id", 0)
                state.setdefault("admin_id", 0)
                return state
        except Exception:
            pass
    return {"items": [], "last_update_id": 0, "admin_id": 0}


def save_state(state):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_FILE)


def fetch_photo(token, file_id, message_id):
    if not file_id:
        return ""
    try:
        info = api(token, "getFile", {"file_id": file_id})
        fpath = (info.get("result") or {}).get("file_path") or ""
        if not fpath:
            return ""
        os.makedirs(IMG_DIR, exist_ok=True)
        ext = os.path.splitext(fpath)[1].lower() or ".jpg"
        if ext not in (".jpg", ".jpeg", ".png", ".webp"):
            ext = ".jpg"
        name = "img_%s%s" % (message_id, ext)
        dest = os.path.join(IMG_DIR, name)
        url = API_BASE + "/file/bot" + token + "/" + fpath
        with urllib.request.urlopen(url, timeout=60) as resp, open(dest, "wb") as out:
            out.write(resp.read())
        return IMG_DIR + "/" + name
    except Exception as exc:
        print("photo error:", exc)
        return ""


HELP_TEXT = (
    "Я публикую объявления о мероприятиях на сайте.\n\n"
    "Пришлите текст объявления (можно с фотографиями) — оно появится на сайте в течение ~10 минут.\n"
    "Первая строка текста станет заголовком.\n\n"
    "Команды:\n"
    "/list — список объявлений с их ID\n"
    "/delete ID — удалить объявление"
)


def delete_item(state, target):
    items = state.get("items") or []
    for it in list(items):
        if str(it.get("id")) == str(target):
            items.remove(it)
            for rel in it.get("images") or []:
                try:
                    os.remove(rel)
                except OSError:
                    pass
            state["items"] = items
            return it
    return None


def handle_message(token, state, msg):
    frm = msg.get("from") or {}
    chat = msg.get("chat") or {}
    from_id = frm.get("id")
    chat_id = chat.get("id") or from_id
    if not from_id:
        return

    admin_id = int(state.get("admin_id") or 0)
    if admin_id == 0:
        state["admin_id"] = from_id
        state["admin_username"] = frm.get("username") or ""
        print("Администратор объявлений назначен: id=%s @%s" % (from_id, state["admin_username"]))
        send(token, chat_id, "Готово! Вы подключены как администратор объявлений.\n\n" + HELP_TEXT)
        return
    if from_id != admin_id:
        print("Сообщение от постороннего пользователя id=%s проигнорировано" % from_id)
        return

    text = (msg.get("text") or msg.get("caption") or "").strip()
    lower = text.lower()

    if lower.startswith("/start") or lower.startswith("/help"):
        send(token, chat_id, HELP_TEXT)
        return

    if lower.startswith("/list"):
        items = state.get("items") or []
        if not items:
            send(token, chat_id, "Объявлений пока нет.")
            return
        lines = ["Объявления:"]
        for it in items[:MAX_ITEMS]:
            lines.append("• %s — %s" % (it.get("id", ""), it.get("title", "") or "(без заголовка)"))
        send(token, chat_id, "\n".join(lines))
        return

    if lower.startswith("/delete"):
        parts = text.split()
        if len(parts) < 2:
            send(token, chat_id, "Формат: /delete ID (ID можно узнать командой /list)")
            return
        removed = delete_item(state, parts[1].strip())
        if removed:
            send(token, chat_id, "Объявление %s удалено." % parts[1].strip())
        else:
            send(token, chat_id, "Объявление с ID %s не найдено." % parts[1].strip())
        return

    images = []
    photos = msg.get("photo") or []
    if photos:
        saved = fetch_photo(token, photos[-1].get("file_id"), msg.get("message_id"))
        if saved:
            images.append(saved)

    group = msg.get("media_group_id") or ""
    items = state.setdefault("items", [])

    if group:
        for it in items:
            if it.get("tg_group") == group:
                if images and images[0] not in (it.get("images") or []):
                    it.setdefault("images", []).append(images[0])
                if text and not it.get("text"):
                    it["text"] = text
                    it["title"] = make_title(text)
                print("Фото добавлено к объявлению %s" % it.get("id"))
                return

    item_id = "tg-%s" % msg.get("message_id")
    if any(str(it.get("id")) == item_id for it in items):
        return

    if not text and not images:
        send(token, chat_id, "Не понял сообщение. Пришлите текст объявления (можно с фото) или /help.")
        return

    ts = msg.get("date") or int(time.time())
    item = {
        "id": item_id,
        "date": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
        "title": make_title(text),
        "text": text,
        "images": images,
    }
    if group:
        item["tg_group"] = group
    items.insert(0, item)
    print("Опубликовано объявление %s" % item_id)
    send(token, chat_id, "Объявление опубликовано ✅\nID: %s\n\nОно появится на сайте в течение ~10 минут." % item_id)


def prune(state):
    items = state.get("items") or []
    items.sort(key=lambda x: x.get("date") or "", reverse=True)
    dropped = items[MAX_ITEMS:]
    state["items"] = items[:MAX_ITEMS]
    for it in dropped:
        for rel in it.get("images") or []:
            try:
                os.remove(rel)
            except OSError:
                pass


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    admin_secret = os.environ.get("TELEGRAM_ADMIN_ID", "").strip()
    if not token:
        print("TELEGRAM_BOT_TOKEN не задан — пропускаю.")
        return 0

    state = load_state()
    if admin_secret.lstrip("-").isdigit():
        state["admin_id"] = int(admin_secret)

    try:
        resp = api(token, "getUpdates", {
            "offset": int(state.get("last_update_id", 0)) + 1,
            "timeout": 0,
            "limit": 100,
            "allowed_updates": json.dumps(["message"]),
        })
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        print("Ошибка Telegram API (HTTP %s): %s" % (exc.code, body))
        return 1
    except urllib.error.URLError as exc:
        print("Нет связи с Telegram API: %s" % exc.reason)
        return 0

    if not resp.get("ok"):
        print("Telegram API ответил ошибкой:", resp.get("description"))
        return 1

    updates = resp.get("result") or []
    print("Новых сообщений: %d" % len(updates))
    for upd in updates:
        uid = upd.get("update_id") or 0
        if uid > int(state.get("last_update_id", 0)):
            state["last_update_id"] = uid
        msg = upd.get("message") or {}
        if msg:
            handle_message(token, state, msg)

    prune(state)
    save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
