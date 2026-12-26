import json
import os
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"].strip()
STATE_PATH = Path("chat-stats-bot/state.json")
KYIV = ZoneInfo("Europe/Kyiv")
API = f"https://api.telegram.org/bot{TOKEN}/"

def api(method, payload=None):
    data = json.dumps(payload or {}).encode()
    req = urllib.request.Request(API + method, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as response:
        result = json.loads(response.read().decode())
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API error in {method}")
    return result["result"]

def load_state():
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"offset": 0, "chat_id": None, "chat_title": "", "date": "", "counts": {}, "names": {}, "last_report_date": ""}

def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def display_name(user):
    name = " ".join(x for x in [user.get("first_name", ""), user.get("last_name", "")] if x).strip()
    if user.get("username"):
        name += f" (@{user['username']})"
    return name or f"Учасник {user.get('id', '')}"

def is_service_message(message):
    service_keys = {
        "new_chat_members", "left_chat_member", "new_chat_title", "new_chat_photo",
        "delete_chat_photo", "group_chat_created", "supergroup_chat_created",
        "channel_chat_created", "pinned_message", "migrate_to_chat_id", "migrate_from_chat_id"
    }
    return any(key in message for key in service_keys)

def process_updates(state):
    while True:
        updates = api("getUpdates", {
            "offset": state["offset"],
            "timeout": 0,
            "limit": 100,
            "allowed_updates": ["message"]
        })
        if not updates:
            break
        for update in updates:
            state["offset"] = update["update_id"] + 1
            message = update.get("message", {})
            chat = message.get("chat", {})
            if chat.get("type") not in ("group", "supergroup"):
                continue
            if state["chat_id"] is None:
                state["chat_id"] = chat["id"]
                state["chat_title"] = chat.get("title", "Telegram-група")
            if chat.get("id") != state["chat_id"]:
                continue
            user = message.get("from", {})
            if not user or user.get("is_bot") or is_service_message(message):
                continue
            today = datetime.now(KYIV).date().isoformat()
            if state.get("date") != today:
                state["date"] = today
                state["counts"] = {}
                state["names"] = {}
            uid = str(user["id"])
            state["counts"][uid] = state["counts"].get(uid, 0) + 1
            state["names"][uid] = display_name(user)
        if len(updates) < 100:
            break

def send_daily_report(state, now):
    today = now.date().isoformat()
    # GitHub Actions scheduled runs can be delayed; send once on the first run at or after 22:00 Kyiv time.
    if now.hour < 22 or state.get("last_report_date") == today:
        return
    if not state.get("chat_id"):
        return
    if state.get("date") != today:
        state["date"] = today
        state["counts"] = {}
        state["names"] = {}
    lines = [f"📊 Статистика повідомлень за {now.strftime('%d.%m.%Y')}", ""]
    if state["counts"]:
        ranked = sorted(state["counts"].items(), key=lambda item: (-item[1], state["names"].get(item[0], "")))
        for index, (uid, count) in enumerate(ranked, 1):
            lines.append(f"{index}. {state['names'].get(uid, 'Учасник')}: {count}")
        lines += ["", f"💬 Усього повідомлень: {sum(state['counts'].values())}"]
    else:
        lines.append("Сьогодні повідомлень не було.")
    api("sendMessage", {"chat_id": state["chat_id"], "text": "\n".join(lines)})
    state["last_report_date"] = today
    state["date"] = today
    state["counts"] = {}
    state["names"] = {}

def main():
    state = load_state()
    process_updates(state)
    send_daily_report(state, datetime.now(KYIV))
    save_state(state)

if __name__ == "__main__":
    main()
