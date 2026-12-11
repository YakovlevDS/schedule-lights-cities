#!/usr/bin/env python3
"""Серверні пуші без Firebase: GitHub Action порівнює старий і новий графік і шле повідомлення в ntfy.
Режими:
  python scripts/notify_ntfy.py snapshot   # ДО scraper.py: качає поточні data/<місто>.json з GitHub Pages у prev/
  python scripts/notify_ntfy.py diff       # ПІСЛЯ scraper.py: порівнює prev/ і data/, шле зміни в ntfy
Топік: <TOPIC_PREFIX>-<місто>-<черга з дефісом>, напр. yakovlevds-svitlo-zaporizhzhia-1-1
"""
import json, os, sys, urllib.request

PAGES = "https://yakovlevds.github.io/schedule-lights-cities/"
CITIES = ["zaporizhzhia", "kyiv", "kharkiv", "odesa", "lviv"]
NTFY = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
PREFIX = os.environ.get("TOPIC_PREFIX", "yakovlevds-svitlo")


def snapshot():
    os.makedirs("prev", exist_ok=True)
    for c in CITIES:
        try:
            with urllib.request.urlopen(f"{PAGES}data/{c}.json", timeout=20) as r:
                open(f"prev/{c}.json", "wb").write(r.read())
        except Exception as e:
            print(f"[{c}] немає попереднього файлу: {e}")


def off_ranges(intervals):
    return ", ".join(i["time"].replace(" - ", "–") for i in intervals if i["status"] == "off") or "без відключень"


def send(topic, title, text):
    req = urllib.request.Request(f"{NTFY}/{topic}", data=text.encode(), method="POST",
                                 headers={"Title": title.encode("utf-8"), "Tags": "bulb"})
    urllib.request.urlopen(req, timeout=20).read()


def diff():
    for c in CITIES:
        try:
            old = json.load(open(f"prev/{c}.json")); new = json.load(open(f"data/{c}.json"))
        except Exception:
            continue
        for day, label in (("today", "сьогодні"), ("tomorrow", "завтра")):
            if day == "tomorrow" and new.get("tomorrow_missing"):
                continue
            if old.get("dates", {}).get(day) != new.get("dates", {}).get(day):
                # дата змінилась (новий день) — порівнюємо лише якщо в старому файлі був той самий день
                continue
            for q, ivs in (new.get(day) or {}).items():
                if (old.get(day) or {}).get(q) != ivs:
                    try:
                        send(f"{PREFIX}-{c}-{q.replace('.', '-')}", f"Черга {q}: графік змінено",
                             f"{label}: відключення {off_ranges(ivs)}")
                        print(f"sent {c} {q} {day}")
                    except Exception as e:   # збій ntfy не має ламати деплой сайту
                        print(f"::warning::ntfy {c} {q}: {e}")


if __name__ == "__main__":
    {"snapshot": snapshot, "diff": diff}[sys.argv[1]]()
