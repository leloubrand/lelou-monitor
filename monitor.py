#!/usr/bin/env python3
"""Проверка сайта lelou.com.ua -> уведомления в Telegram (бот CRM).
Секреты: TG_TOKEN, TG_CHAT_ID (из GitHub Secrets). Только stdlib."""
import json, os, ssl, socket, sys, time, urllib.request, urllib.parse
from datetime import datetime, timezone

CHECKS = [
    # (название, url, текст, который должен быть на странице или None)
    ("Головна",   "https://lelou.com.ua/",           "lelou"),
    ("Кошик",     "https://lelou.com.ua/cart/",      None),
    ("Оформлення", "https://lelou.com.ua/checkout/", None),
    ("CRM",       "https://crm.lelou.com.ua/wp-login.php", None),
]
SLOW_SEC = 8
SSL_WARN_DAYS = 10
STATE = "state.json"
TOKEN = os.environ.get("TG_TOKEN", "")
CHAT = os.environ.get("TG_CHAT_ID", "")

def fetch(url, must):
    t = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": "lelou-monitor/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(400000).decode("utf-8", "ignore").lower()
            code = r.status
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}", time.time() - t
    except Exception as e:
        return f"{type(e).__name__}: {str(e)[:80]}", time.time() - t
    dt = time.time() - t
    if code != 200:
        return f"HTTP {code}", dt
    if must and must.lower() not in body:
        return f"на сторінці немає «{must}»", dt
    if "critical error" in body or "fatal error" in body[:5000]:
        return "помилка PHP на сторінці", dt
    return None, dt

def check(name, url, must):
    err, dt = None, 0
    for i in range(3):  # 3 попытки, чтобы не ловить единичные сбои
        err, dt = fetch(url, must)
        if not err:
            break
        time.sleep(15)
    return err, dt

def ssl_days(host):
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=10) as s:
            with ctx.wrap_socket(s, server_hostname=host) as ss:
                exp = ssl.cert_time_to_seconds(ss.getpeercert()["notAfter"])
        return int((exp - time.time()) // 86400)
    except Exception:
        return None

def send(text):
    if not TOKEN or not CHAT:
        print("NO TG SECRETS:", text); return
    for chat in [c.strip() for c in CHAT.split(",") if c.strip()]:  # несколько получателей через запятую
        data = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/sendMessage", data, timeout=20)
        except Exception as e:  # один недоступный получатель не должен ломать остальных
            print("send failed:", type(e).__name__)  # id получателя в публичный лог не пишем

def main():
    try:
        st = json.load(open(STATE))
    except Exception:
        st = {"down": {}, "ssl_warned": False}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    changed = False
    for name, url, must in CHECKS:
        err, dt = check(name, url, must)
        print(name, err or f"ok {dt:.1f}s")
        was = st["down"].get(name)
        if err and not was:
            st["down"][name] = {"since": now, "err": err}; changed = True
            send(f"🔴 {name} не працює\n{url}\n{err}")
        elif not err and was:
            mins = int((datetime.now(timezone.utc) - datetime.strptime(was["since"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() // 60)
            del st["down"][name]; changed = True
            send(f"🟢 {name} знову працює (лежав ~{mins} хв)\n{url}")
        elif not err and dt > SLOW_SEC:
            print("slow", name)
    d = ssl_days("lelou.com.ua")
    if d is not None and d < SSL_WARN_DAYS and not st.get("ssl_warned"):
        st["ssl_warned"] = True; changed = True
        send(f"🟠 SSL-сертифікат lelou.com.ua спливає через {d} дн.")
    elif d is not None and d >= SSL_WARN_DAYS and st.get("ssl_warned"):
        st["ssl_warned"] = False; changed = True
    # напоминание раз в 45 дней (заодно коммит state.json продлевает активность репозитория)
    last = st.get("last_reminder")
    due = True
    if last:
        due = (datetime.now(timezone.utc) - datetime.strptime(last, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).days >= 45
    if due:
        st["last_reminder"] = now; changed = True
        if last:  # при самом первом запуске не спамим
            send("🔔 Нагадування: монітор сайту працює. Раз на пару місяців зайдіть і переконайтесь, що розклад не вимкнено (GitHub вимикає його після 60 днів без активності):\nhttps://github.com/leloubrand/lelou-monitor/actions")
    if changed:
        json.dump(st, open(STATE, "w"), ensure_ascii=False, indent=1)

if __name__ == "__main__":
    if os.environ.get("TEST_MESSAGE") == "true":
        send("🧪 Тест моніторингу Lelou: повідомлення доходять")
    else:
        main()
