import json
import os
import urllib.request
import urllib.error
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"].strip()
STATE_PATH = Path("chat-stats-bot/state.json")
KYIV = ZoneInfo("Europe/Kyiv")
API = f"https://api.telegram.org/bot{TOKEN}/"


def api(method, payload=None):
    data = json.dumps(payload or {}).encode()
    last_error = None

    # Retry temporary network failures, Telegram rate limits and server errors.
    for attempt in range(5):
        req = urllib.request.Request(
            API + method,
            data=data,
            headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                result = json.loads(response.read().decode())

            if result.get("ok"):
                return result["result"]

            description = result.get("description", "unknown Telegram error")
            error_code = int(result.get("error_code", 0))
            retry_after = int(result.get("parameters", {}).get("retry_after", 0))
            last_error = RuntimeError(f"{method}: {description}")

            retryable = error_code == 429 or error_code >= 500
            if not retryable or attempt == 4:
                raise last_error

            delay = min(retry_after or (2 ** attempt), 30)

        except urllib.error.HTTPError as error:
            try:
                details = json.loads(error.read().decode())
                description = details.get("description", str(error))
                retry_after = int(details.get("parameters", {}).get("retry_after", 0))
            except Exception:
                description = str(error)
                retry_after = 0

            last_error = RuntimeError(f"{method}: {description}")
            retryable = error.code == 429 or 500 <= error.code < 600
            if not retryable or attempt == 4:
                raise last_error from error

            delay = min(retry_after or (2 ** attempt), 30)

        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as error:
            last_error = error
            if attempt == 4:
                raise RuntimeError(
                    f"{method}: temporary failure after 5 attempts: {error}"
                ) from error
            delay = min(2 ** attempt, 16)

        print(
            f"{method} temporarily failed; retry {attempt + 1}/4 "
            f"in {delay}s: {last_error}"
        )
        time.sleep(delay)

    raise RuntimeError(f"{method}: {last_error}")

def load_state():
    if STATE_PATH.exists():
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    else:
        state = {
            "offset": 0,
            "chat_id": None,
            "chat_title": "",
            "date": "",
            "counts": {},
            "names": {},
            "last_report_date": ""
        }
    state.setdefault("history", {})
    state.setdefault("profile_directory", {})
    # Seed the lookup directory from already saved names so older active members
    # can be found by /profile @username without waiting for another message.
    saved_name_sets = [state.get("names", {})]
    saved_name_sets.extend(
        record.get("names", {}) for record in state["history"].values()
    )
    for saved_names in saved_name_sets:
        for uid, saved_name in saved_names.items():
            if uid not in state["profile_directory"]:
                username = ""
                if "(@" in saved_name and saved_name.endswith(")"):
                    username = saved_name.rsplit("(@", 1)[1][:-1]
                state["profile_directory"][uid] = {
                    "name": saved_name,
                    "username": username
                }
    # Count messages from the moment this feature is enabled.
    if "total_messages" not in state:
        state["total_messages"] = sum(state.get("counts", {}).values())
    state.setdefault(
        "next_milestone",
        (state["total_messages"] // 100 + 1) * 100
    )
    return state


def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8"
    )


def display_name(user):
    name = " ".join(
        x for x in [user.get("first_name", ""), user.get("last_name", "")]
        if x
    ).strip()
    if user.get("username"):
        name += f" (@{user['username']})"
    return name or "Учасник"


def is_service_message(message):
    service_keys = {
        "new_chat_members", "left_chat_member", "new_chat_title",
        "new_chat_photo", "delete_chat_photo", "group_chat_created",
        "supergroup_chat_created", "channel_chat_created", "pinned_message",
        "migrate_to_chat_id", "migrate_from_chat_id"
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
        print(f"Telegram updates received: {len(updates)}")
        if not updates:
            break

        for update in updates:
            state["offset"] = update["update_id"] + 1
            message = update.get("message", {})
            chat = message.get("chat", {})
            if chat.get("type") == "private":
                text = message.get("text", "").strip()
                parts = text.split(maxsplit=1)
                command = parts[0].split("@", 1)[0].lower() if parts else ""
                if command == "/profile":
                    target_username = parts[1].strip().split()[0] if len(parts) > 1 else None
                    send_profile(state, chat["id"], message.get("from", {}), target_username)
                elif command == "/say":
                    print("Received /say command in private chat.")
                    announcement = parts[1].strip() if len(parts) > 1 else ""
                    user_id = message.get("from", {}).get("id")
                    # Confirm that the bot has picked up the request before validation/delivery.
                    api("sendMessage", {
                        "chat_id": chat["id"],
                        "text": (
                            "⏳ Повідомлення отримано! Перевіряю права та можливість "
                            "відправлення в групу. Зачекай, будь ласка…"
                        )
                    })
                    if not state.get("chat_id"):
                        api("sendMessage", {
                            "chat_id": chat["id"],
                            "text": "⚠️ Бот ще не визначив групу. Напиши будь-яке повідомлення в групі й повтори /say."
                        })
                    else:
                        try:
                            member = api("getChatMember", {
                                "chat_id": state["chat_id"],
                                "user_id": user_id
                            })
                            print(f"/say sender group status: {member.get('status')}")
                        except Exception as error:
                            print(f"/say permission check failed: {error}")
                            api("sendMessage", {
                                "chat_id": chat["id"],
                                "text": "⚠️ Не вдалося перевірити права адміністратора. Переконайся, що бот є адміністратором групи. Деталі: " + str(error)[:250]
                            })
                            continue

                        if member.get("status") not in ("creator", "administrator"):
                            api("sendMessage", {
                                "chat_id": chat["id"],
                                "text": "⛔ Команда /say доступна лише адміністраторам цієї групи."
                            })
                        elif not announcement:
                            api("sendMessage", {
                                "chat_id": chat["id"],
                                "text": "Напиши так: /say Текст повідомлення"
                            })
                        else:
                            try:
                                sent = api("sendMessage", {
                                    "chat_id": state["chat_id"],
                                    "text": announcement
                                })
                            except Exception as error:
                                print(f"/say group delivery failed after retries: {error}")
                                # Keep this update pending so the next scheduled run retries it.
                                state["offset"] = update["update_id"]
                                try:
                                    api("sendMessage", {
                                        "chat_id": chat["id"],
                                        "text": "⚠️ Telegram тимчасово не прийняв повідомлення. Бот спробує ще раз автоматично."
                                    })
                                except Exception as notify_error:
                                    print(f"/say failure notice could not be sent: {notify_error}")
                                return

                            print(f"/say delivered to group; message_id={sent.get('message_id')}")
                            # A failed private confirmation must not cause the group post to be repeated.
                            try:
                                api("sendMessage", {
                                    "chat_id": chat["id"],
                                    "text": "✅ Повідомлення надіслано в групу."
                                })
                            except Exception as notify_error:
                                print(f"/say success confirmation could not be sent: {notify_error}")
                continue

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
            state.setdefault("profile_directory", {})[uid] = {
                "name": display_name(user),
                "username": user.get("username", "")
            }

            message_text = message.get("text", "").strip()
            command_parts = message_text.split(maxsplit=1)
            command = command_parts[0].split("@", 1)[0].lower() if command_parts else ""
            if command == "/profile":
                target_username = command_parts[1].strip().split()[0] if len(command_parts) > 1 else None
                if not target_username or not target_username.startswith("@"):
                    api("sendMessage", {
                        "chat_id": chat["id"],
                        "text": "Щоб подивитися профіль конкретної людини, напиши: /profile @username"
                    })
                else:
                    # In the group, show only the explicitly requested member's profile.
                    send_profile(state, chat["id"], user, target_username)
                continue

            state["counts"][uid] = state["counts"].get(uid, 0) + 1
            state["names"][uid] = display_name(user)

            # Celebrate every 100 human messages counted by this bot.
            state["total_messages"] = state.get("total_messages", 0) + 1
            while state["total_messages"] >= state.get("next_milestone", 100):
                milestone = state["next_milestone"]
                api("sendMessage", {
                    "chat_id": state["chat_id"],
                    "text": (
                        f"🎉 У чаті вже {milestone} повідомлень!\n"
                        f"📊 Загальна кількість: {state['total_messages']}\n"
                        "Так тримати! 💙"
                    )
                })
                state["next_milestone"] = milestone + 100

        if len(updates) < 100:
            break



def send_profile(state, chat_id, requester, target_username=None):
    directory = state.setdefault("profile_directory", {})
    target = None

    if target_username:
        wanted = target_username.lstrip("@").casefold()
        for uid, entry in directory.items():
            if entry.get("username", "").casefold() == wanted:
                target = (uid, entry)
                break
    else:
        uid = str(requester.get("id", ""))
        if uid in directory:
            target = (uid, directory[uid])

    if not target:
        message = (
            f"Не знайшов учасника @{target_username.lstrip('@')}. "
            "Він має хоча б раз написати повідомлення в групі."
            if target_username else
            "Поки не маю твоєї статистики. Напиши звичайне повідомлення в групі й повтори /profile."
        )
        api("sendMessage", {"chat_id": chat_id, "text": message})
        return

    uid, entry = target
    now = datetime.now(KYIV)
    today = now.date().isoformat()
    current_counts = state.get("counts", {}) if state.get("date") == today else {}

    history = state.get("history", {})
    today_record = history.get(today, {})
    today_count = today_record.get("counts", {}).get(uid, 0) + current_counts.get(uid, 0)

    last_30_days = 0
    cutoff = (now.date() - timedelta(days=29)).isoformat()
    for day, record in history.items():
        if day >= cutoff:
            last_30_days += record.get("counts", {}).get(uid, 0)
    # Include today's live counters, which may have arrived after the 22:00 report.
    last_30_days += current_counts.get(uid, 0)

    today_ranking = dict(today_record.get("counts", {}))
    for member_id, count in current_counts.items():
        today_ranking[member_id] = today_ranking.get(member_id, 0) + count
    ranked_ids = sorted(today_ranking, key=lambda item: (-today_ranking[item], item))
    place = ranked_ids.index(uid) + 1 if uid in ranked_ids else None

    lines = [
        f"👤 ПРОФІЛЬ: {entry.get('name') or 'Учасник'}",
        "━━━━━━━━━━━━━━",
        f"💬 Повідомлень сьогодні: {today_count}",
        f"📅 За останні 30 днів: {last_30_days}",
        f"🏆 Місце сьогодні: {place if place else 'поки немає в рейтингу'}"
    ]
    api("sendMessage", {"chat_id": chat_id, "text": "\n".join(lines)})

def day_total(day_data):
    return sum(day_data.get("counts", {}).values())


def active_streak(uid, today, history):
    streak = 0
    day = today
    while True:
        record = history.get(day.isoformat())
        if not record or record.get("counts", {}).get(uid, 0) <= 0:
            break
        streak += 1
        day -= timedelta(days=1)
    return streak


def build_report(state, now):
    today = now.date()
    today_key = today.isoformat()
    counts = state.get("counts", {})
    names = state.get("names", {})
    history = state.setdefault("history", {})

    # Save today's finished results so future reports can compare days and streaks.
    history[today_key] = {
        "counts": dict(counts),
        "names": dict(names)
    }
    # Keep only the latest 30 days to keep the state file small.
    cutoff = (today - timedelta(days=29)).isoformat()
    state["history"] = {
        day: data for day, data in history.items() if day >= cutoff
    }
    history = state["history"]

    total = sum(counts.values())
    participants = len(counts)
    ranked = sorted(
        counts.items(),
        key=lambda item: (-item[1], names.get(item[0], ""))
    )

    lines = [
        f"🏆 ПІДСУМКИ ЧАТУ — {now.strftime('%d.%m.%Y')}",
        "━━━━━━━━━━━━━━"
    ]

    if not ranked:
        lines += ["Сьогодні було тихо 🤫", "💬 Повідомлень: 0"]
    else:
        lines.append("🔥 Найактивніші сьогодні:")
        for index, (uid, count) in enumerate(ranked[:10], 1):
            medal = {1: "🥇", 2: "🥈", 3: "🥉"}.get(index, f"{index}.")
            lines.append(f"{medal} {names.get(uid, 'Учасник')}: {count}")

        leaders = [uid for uid, count in ranked if count == ranked[0][1]]
        if len(leaders) == 1:
            lines += ["", f"👑 Король/королева чату: {names.get(leaders[0], 'Учасник')}"]
        else:
            leader_names = ", ".join(names.get(uid, "Учасник") for uid in leaders[:3])
            lines += ["", f"👑 Сьогодні нічия: {leader_names}"]

        streaks = [
            (active_streak(uid, today, history), names.get(uid, "Учасник"))
            for uid in counts
        ]
        best_streak = max((item[0] for item in streaks), default=0)
        if best_streak >= 2:
            streak_names = ", ".join(
                name for streak, name in streaks if streak == best_streak
            )
            lines.append(f"⚡ Серія активності: {streak_names} — {best_streak} дн.")

        lines += [
            "",
            f"💬 Усього повідомлень: {total}",
            f"👥 Активних учасників: {participants}"
        ]

    yesterday = (today - timedelta(days=1)).isoformat()
    previous = history.get(yesterday)
    if previous is not None:
        difference = total - day_total(previous)
        if difference > 0:
            comparison = f"📈 На {difference} повідомлень більше, ніж учора"
        elif difference < 0:
            comparison = f"📉 На {abs(difference)} повідомлень менше, ніж учора"
        else:
            comparison = "➖ Стільки ж повідомлень, як учора"
        lines.append(comparison)
    else:
        lines.append("📅 Порівняння з учора з’явиться після ще одного звітного дня.")

    lines += ["", "Дякую всім за активність! 💙"]
    return "\n".join(lines)


def send_daily_report(state, now):
    today = now.date().isoformat()
    # Scheduled runs may be delayed; send once on the first run at or after 22:00 Kyiv time.
    if now.hour < 22:
        print(f"Daily report not due yet: Kyiv time is {now.strftime('%H:%M')}.")
        return
    if state.get("last_report_date") == today:
        print(f"Daily report already sent for {today}; skipping duplicate.")
        return
    if not state.get("chat_id"):
        print("Daily report cannot be sent: group chat_id is missing.")
        return
    print(f"Daily report is due for {today}; preparing delivery to configured group.")

    if state.get("date") != today:
        state["date"] = today
        state["counts"] = {}
        state["names"] = {}

    report = build_report(state, now)
    sent = api("sendMessage", {
        "chat_id": state["chat_id"],
        "text": report
    })
    print(
        f"Daily report delivered successfully for {today}; "
        f"Telegram message_id={sent.get('message_id')}."
    )

    # Mark the date only after Telegram confirms delivery.
    state["last_report_date"] = today
    state["date"] = today
    state["counts"] = {}
    state["names"] = {}



def send_health_check(state, now):
    """Send a group health message at most once every 30 minutes."""
    if not state.get("chat_id"):
        print("Health check skipped: group chat is not configured.")
        return

    last_value = state.get("last_health_check")
    if last_value:
        try:
            last_check = datetime.fromisoformat(last_value)
            if last_check.tzinfo is None:
                last_check = last_check.replace(tzinfo=KYIV)
            if now - last_check < timedelta(minutes=30):
                return
        except (TypeError, ValueError):
            print("Invalid last_health_check value; sending a fresh check.")

    api("sendMessage", {
        "chat_id": state["chat_id"],
        "text": f"🟢 Перевірка: бот працює. Час: {now.strftime('%H:%M')} (Київ)."
    })
    state["last_health_check"] = now.isoformat()
    print("30-minute health check sent successfully.")


def main():
    # Register the command so Telegram shows it in the slash-command menu.
    api("setMyCommands", {
        "commands": [
            {"command": "say", "description": "Надіслати повідомлення в групу"},
            {"command": "profile", "description": "Показати свою статистику"}
        ],
        "scope": {"type": "all_private_chats"}
    })
    api("setMyCommands", {
        "commands": [
            {"command": "profile", "description": "Показати статистику учасника"}
        ],
        "scope": {"type": "all_group_chats"}
    })
    # Add an explicit command scope for the user's statistics group.
    # This makes /profile appear in that group's slash-command menu.
    api("setMyCommands", {
        "commands": [
            {"command": "profile", "description": "Показати статистику учасника"}
        ],
        "scope": {"type": "chat", "chat_id": -1004424078823}
    })
    state = load_state()
    process_updates(state)
    print(f"Milestone counter: {state.get('total_messages', 0)}; next: {state.get('next_milestone', 100)}")
    now = datetime.now(KYIV)
    send_health_check(state, now)
    send_daily_report(state, now)
    save_state(state)


if __name__ == "__main__":
    main()
