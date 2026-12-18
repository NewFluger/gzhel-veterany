#!/usr/bin/env python3
"""Выгружает фотографии и тексты из группы MAX в max-news.json для сайта.

Как пользоваться (подробности — в README.md):
  1. Создайте бота в MAX, получите токен: https://dev.max.ru
  2. Добавьте бота в группу и назначьте его администратором с правом читать сообщения.
  3. Запустите: python max_news_bot.py --find-chat
     (токен можно передать через --token или переменную окружения MAX_BOT_TOKEN)
  4. Бот напечатает chat_id группы. Запустите:
       python max_news_bot.py --chat-id CHAT_ID
  5. Появится max-news.json — положите его рядом с index.html на сайте.

Скрипт использует только стандартную библиотеку Python (3.8+).
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API = "https://platform-api2.max.ru"
TITLE_MAX_LEN = 90


def api_get(path, token, params=None):
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params, doseq=True)
    req = urllib.request.Request(url, headers={"Authorization": token, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:400]
        raise SystemExit("Ошибка API MAX (HTTP %s): %s" % (e.code, body))
    except urllib.error.URLError as e:
        raise SystemExit("Нет связи с API MAX: %s" % e.reason)


def make_title(text):
    for line in (text or "").splitlines():
        line = line.strip()
        if line and not set(line) <= set(".!?~-—–*= "):
            return line[:TITLE_MAX_LEN] + ("…" if len(line) > TITLE_MAX_LEN else "")
    return ""


def extract_images(msg):
    images = []
    body = msg.get("body") or {}
    for att in body.get("attachments") or []:
        if att.get("type") != "image":
            continue
        payload = att.get("payload") or {}
        url = payload.get("url") or ""
        if url and url not in images:
            images.append(url)
    return images


def to_item(msg):
    body = msg.get("body") or {}
    text = (body.get("text") or "").strip()
    images = extract_images(msg)
    if not text and not images:
        return None
    ts = msg.get("timestamp") or 0
    date = datetime.fromtimestamp(ts / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")
    sender = msg.get("sender") or {}
    author = " ".join(x for x in (sender.get("first_name"), sender.get("last_name")) if x).strip()
    return {"title": make_title(text), "text": text, "date": date, "images": images, "author": author}


def dump(path, items):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"items": items}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    print("Сохранено %d сообщений: %s" % (len(items), os.path.abspath(path)))


def cmd_find_chat(args):
    print("Жду новости из группы MAX. Напишите сообщение в группу (бот должен быть в ней администратором)...")
    marker = None
    found = {}
    deadline = time.time() + args.wait
    while time.time() < deadline:
        params = {"timeout": 20, "limit": 100, "types": ["message_created", "bot_added"]}
        if marker is not None:
            params["marker"] = marker
        data = api_get("/updates", args.token, params)
        for upd in data.get("updates") or []:
            cid = upd.get("chat_id")
            msg = upd.get("message") or {}
            if cid:
                found[str(cid)] = upd.get("update_type", "chat")
            rec = msg.get("recipient") or {}
            if rec.get("chat_id") and rec.get("chat_type") == "chat":
                found[str(rec["chat_id"])] = "группа"
        marker = data.get("marker")
        if found:
            break
    if not found:
        print("Ничего не пришло за %d сек. Попробуйте ещё раз и напишите сообщение в группу." % args.wait)
        return
    print("\nНайденные чаты:")
    for cid, kind in found.items():
        print("  chat_id = %s  (%s)" % (cid, kind))


def cmd_export(args):
    data = api_get("/messages", args.token, {"chat_id": args.chat_id, "count": args.count})
    messages = data.get("messages") or []
    if args.raw:
        for m in messages[:2]:
            print(json.dumps(m, ensure_ascii=False)[:1200])
    items = [it for it in (to_item(m) for m in messages if isinstance(m, dict)) if it]
    items.sort(key=lambda x: x["date"], reverse=True)
    dump(args.out, items)


def main():
    p = argparse.ArgumentParser(description="Выгрузка постов группы MAX в max-news.json для сайта")
    p.add_argument("--token", default=os.environ.get("MAX_BOT_TOKEN", ""), help="токен бота MAX")
    p.add_argument("--find-chat", action="store_true", help="найти chat_id группы по новым сообщениям")
    p.add_argument("--wait", type=int, default=90, help="сколько секунд ждать сообщение в режиме --find-chat")
    p.add_argument("--chat-id", help="ID группы MAX")
    p.add_argument("--count", type=int, default=50, help="сколько последних сообщений взять (1-100)")
    p.add_argument("--out", default="max-news.json", help="куда сохранить JSON")
    p.add_argument("--raw", action="store_true", help="напечатать первые сообщения как JSON для отладки")
    args = p.parse_args()

    if not args.token:
        raise SystemExit("Нужен токен бота: --token ... или переменная окружения MAX_BOT_TOKEN.")

    if args.find_chat:
        cmd_find_chat(args)
    elif args.chat_id:
        cmd_export(args)
    else:
        raise SystemExit("Укажите --find-chat (найти chat_id группы) или --chat-id (выгрузить сообщения).")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nОстановлено.")
        sys.exit(0)
