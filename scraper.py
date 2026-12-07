import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

URL = "https://www.zoe.com.ua/outage/"
# Готовые зеркала в формате DTEK/OE (fact.data[ts]["GPV1.1"][час]):
GH_OE = "https://raw.githubusercontent.com/yaroslav2901/OE_OUTAGE_DATA/main/data/"      # обленерго
GH_BK = "https://raw.githubusercontent.com/Baskerville42/outage-data-ua/main/data/"     # ДТЕК (Київ, Одеса)
# Публичный API Yasno (ДТЕК): регион/оператор
YASNO_URL = ("https://app.yasno.ua/api/blackout-service/public/shutdowns/"
             "regions/{region}/dsos/{dso}/planned-outages")
TELEGRAM_URL = "https://t.me/s/Zaporizhzhyaoblenergo_news"
OUT_FILE = "schedule.json"      # старый путь, остаётся для Запоріжжя (уже установленные PWA)
DATA_DIR = "data"               # data/<город>.json
DEBUG_FILE = "debug_page.html"
TZ = ZoneInfo("Europe/Kyiv")  # GitHub Actions работает в UTC, а дни нужны по Киеву

QUEUES = ["1.1", "1.2", "2.1", "2.2", "3.1", "3.2",
          "4.1", "4.2", "5.1", "5.2", "6.1", "6.2"]

MONTHS = {
    "січня": 1, "лютого": 2, "березня": 3, "квітня": 4, "травня": 5, "червня": 6,
    "липня": 7, "серпня": 8, "вересня": 9, "жовтня": 10, "листопада": 11, "грудня": 12,
}

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.7",
    "Cache-Control": "no-cache",
}

# Метка очереди: "Черга 1.1", "1.1:", "▪️ Черга 1.1 з 00:00 ..."
# (?<![\d.,]) и (?!\d) отсекают куски дат и времени вроде 21.11, 1.12, 2.2026
LABEL_RE = re.compile(
    r"(?<![\d.,:])(?:[Чч]ерга\s*|[Гг]рупа\s*|[Пп]ідчерга\s*)?([1-6]\.[12])(?!\d)"
    r"(?=[\s:\-.(]*(?:з\s+|із\s+)?(?:\d{1,2}:\d{2}|не\s|без\s|відсутн|відключ|електро|світл))"
)

TERMINATORS_RE = re.compile(
    r"У разі|За розпорядженням|Актуальну|Слідкуйте|Попереджаємо|Будь ласка|"
    r"Графік може|Просимо|Увага|Читайте також|Поділитися",
    re.IGNORECASE,
)

TIME_RANGE_RE = re.compile(
    r"(\d{1,2}):(\d{2})\s*(?:-|до|по)\s*(\d{1,2}):(\d{2})", re.IGNORECASE
)

DATE_RE = re.compile(
    r"(?<![\d.])(\d{1,2})\s+(" + "|".join(MONTHS) + r")(?:\s+(\d{4}))?"
    r"|(?<![\d.])(\d{1,2})\.(0[1-9]|1[0-2])(?:\.(\d{4}|\d{2}))?(?![\d:])",
    re.IGNORECASE,
)


# ───────────────────────── загрузка ─────────────────────────

def fetch(url, retries=3):
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            print(f"[fetch] {url} -> HTTP {r.status_code}, {len(r.content)} bytes "
                  f"(attempt {attempt})")
            if r.status_code == 200:
                r.encoding = "utf-8"
                return r.text
        except requests.RequestException as e:
            print(f"[fetch] {url} -> ошибка: {e} (attempt {attempt})")
        time.sleep(3 * attempt)
    return None


# ───────────────────────── парсинг ─────────────────────────

def html_to_text(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer"]):
        tag.decompose()  # header НЕ удаляем: в нём часто стоит заголовок поста с датой
    text = soup.get_text(separator=" ", strip=True)
    text = text.replace("–", "-").replace("—", "-").replace("−", "-").replace("\xa0", " ")
    return re.sub(r"\s+", " ", text), soup


def pick_year(day, month, year_str, today):
    if year_str:
        y = int(year_str)
        return y + 2000 if y < 100 else y
    # без года: берём тот год, при котором дата ближе всего к сегодня (переход декабрь/январь)
    best = None
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if best is None or abs((d - today).days) < abs((best - today).days):
            best = d
    return best.year if best else today.year


# Дата, которая относится к времени публикации/обновления, а не к самому графику:
# "оновлено 06.12", "станом на 06.12", "опубліковано 06.12"
STAMP_BEFORE_RE = re.compile(
    r"(оновлен\w*|станом\s+на|опубліковано|змін\w*|актуальн\w*|від)\s*[:\-]?\s*(?:о\s+\d{1,2}:\d{2}\s*)?$",
    re.IGNORECASE,
)
# Относительные указания: "на завтра", "на сьогодні"
RELATIVE_RE = re.compile(r"(?<!\w)на\s+(завтра|сьогодні)(?!\w)", re.IGNORECASE)


def find_date(window, today, base=None):
    """Дата, на которую составлен график, из текста перед блоком очередей.

    Приоритет: дата графика ("на 7 грудня", "на завтра") важнее даты обновления
    ("оновлено 06.12") — раньше брали просто последнюю дату, из-за чего пост
    с графиком на завтра получал сегодняшнюю дату и терялся.
    base — день публикации поста (для "на завтра"); по умолчанию today.
    """
    base = base or today
    targets, stamps = [], []          # (позиция, дата)
    for m in DATE_RE.finditer(window):
        try:
            if m.group(2):
                day, month, ys = int(m.group(1)), MONTHS[m.group(2).lower()], m.group(3)
            else:
                day, month, ys = int(m.group(4)), int(m.group(5)), m.group(6)
            d = date(pick_year(day, month, ys, today), month, day)
        except (ValueError, KeyError):
            continue
        tail = window[max(0, m.start() - 40):m.start()]
        (stamps if STAMP_BEFORE_RE.search(tail) else targets).append((m.start(), d))
    for m in RELATIVE_RE.finditer(window):
        d = base + timedelta(days=1) if m.group(1).lower() == "завтра" else base
        targets.append((m.start(), d))

    if targets:
        return max(targets)[1]        # последнее по тексту указание на дату графика
    if stamps:
        return max(stamps)[1]         # хоть что-то, если других дат нет
    return None


def to_min(h, m):
    return int(h) * 60 + int(m)


def fmt(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def extract_intervals(segment):
    """Текст очереди -> список {'time': 'HH:MM - HH:MM', 'status': 'on'|'off'}."""
    off = []
    for h1, m1, h2, m2 in TIME_RANGE_RE.findall(segment):
        s, e = to_min(h1, m1), to_min(h2, m2)
        if not (0 <= s <= 1440 and 0 <= e <= 1440):
            continue
        if e == 0:                       # "21:00 - 00:00" -> до конца суток
            e = 1440
        if e > s:
            off.append((s, e))
        elif e < s:                      # "22:00 - 02:00" через полночь
            off.append((s, 1440))
            off.append((0, e))

    return intervals_from_off(off)


def intervals_from_off(off):
    """Список (start_min, end_min) отключений -> интервалы on/off на сутки."""
    if not off:
        return [{"time": "00:00 - 24:00", "status": "on"}]

    off = sorted(off)
    merged = [list(off[0])]
    for s, e in off[1:]:
        if s <= merged[-1][1]:           # пересекаются или стыкуются
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])

    result, cur = [], 0
    for s, e in merged:
        if s > cur:
            result.append({"time": f"{fmt(cur)} - {fmt(s)}", "status": "on"})
        result.append({"time": f"{fmt(s)} - {fmt(e)}", "status": "off"})
        cur = e
    if cur < 1440:
        result.append({"time": f"{fmt(cur)} - 24:00", "status": "on"})
    return result


def parse_blocks(flat_text, today, base=None):
    """Находит все блоки '1.1 ... 6.2' и определяет дату каждого."""
    labels = list(LABEL_RE.finditer(flat_text))

    # группируем: новый блок начинается, когда очередь повторяется
    groups, cur, seen = [], [], set()
    for m in labels:
        q = m.group(1)
        if q in seen:
            groups.append(cur)
            cur, seen = [], set()
        cur.append(m)
        seen.add(q)
    if cur:
        groups.append(cur)

    blocks, prev_end = [], 0
    for g in groups:
        if len(g) < 6:  # шум: упоминание пары очередей в тексте
            continue
        queues = {}
        for i, m in enumerate(g):
            end = g[i + 1].start() if i + 1 < len(g) else len(flat_text)
            seg = flat_text[m.end():end]
            t = TERMINATORS_RE.search(seg)
            if t:
                seg = seg[:t.start()]
            queues[m.group(1)] = extract_intervals(seg[:400])
        window = flat_text[max(prev_end, g[0].start() - 600):g[0].start()]
        blocks.append({"date": find_date(window, today, base), "queues": queues})
        prev_end = g[-1].end()
    return blocks


def full_queues(partial, queues=None):
    return {q: partial.get(q, [{"time": "00:00 - 24:00", "status": "on"}]) for q in (queues or QUEUES)}


def candidate_links(soup, base):
    host = urlparse(base).netloc
    urls = []
    for a in soup.find_all("a", href=True):
        label = a.get_text(" ", strip=True)
        if not re.search(r"графік|відключен|гпв", label, re.IGNORECASE):
            continue
        u = urljoin(base, a["href"])
        if urlparse(u).netloc == host and u.rstrip("/") != base.rstrip("/") and u not in urls:
            urls.append(u)
    return urls[:6]


def load_previous(path=OUT_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def blocks_to_days(blocks):
    """Блоки -> {date: queues}; при дублях дат побеждает первый блок.
    Неполный блок (меньше 12 очередей) пропускаем: иначе недостающие очереди
    превратились бы в ложное "свет есть весь день"."""
    days = {}
    for b in blocks:
        if len(b["queues"]) < len(QUEUES):
            print(f"[parse] блок {b['date']} неполный ({len(b['queues'])}/12), пропускаю")
            continue
        if b["date"] and b["date"] not in days:
            days[b["date"]] = full_queues(b["queues"])
    return days


# ───────────── источник: готовый GPV-JSON (обленерго / ДТЕК-зеркала) ─────────────

CELL_OFF = {
    "no": [(0, 60)], "maybe": [(0, 60)],
    "first": [(0, 30)], "mfirst": [(0, 30)],
    "second": [(30, 60)], "msecond": [(30, 60)],
}


def queue_key(q):
    a, b = q.split(".")
    return int(a), int(b)


def parse_json_source(payload):
    """Формат DTEK/OE: fact.data[unix_ts_полуночи][GPV1.1][1..24] = yes|no|first|second.
    Очереди берутся из самих данных (в разных городах их может быть не 12).
    Возвращает {date: {queue: intervals}}."""
    days = {}
    data = (payload.get("fact") or {}).get("data") or {}
    for ts, groups in data.items():
        try:
            day = datetime.fromtimestamp(int(ts), TZ).date()
        except (ValueError, OSError):
            continue
        queues, non_empty = {}, 0
        for key, cells in (groups or {}).items():
            m = re.fullmatch(r"GPV(\d+\.\d+)", key)
            if not m:
                continue
            off = []
            for hour_key, val in (cells or {}).items():
                try:
                    start = (int(hour_key) - 1) * 60
                except ValueError:
                    continue
                for a, b in CELL_OFF.get(str(val).lower(), []):
                    off.append((start + a, start + b))
            queues[m.group(1)] = intervals_from_off(off)
            non_empty += bool(cells)
        if non_empty >= 6:          # пустой/недозаполненный день не берём
            days[day] = queues
    return days


def normalize_days(days):
    """Выравниваем набор очередей между днями (недостающие = свет есть)."""
    qs = sorted({q for d in days.values() for q in d}, key=queue_key)
    return {day: full_queues(q, qs) for day, q in days.items()}


def make_json_source(urls):
    def source(today):
        tomorrow = today + timedelta(days=1)
        merged = {}
        for url in urls:
            txt = fetch(url, retries=2)
            if not txt:
                continue
            try:
                days = parse_json_source(json.loads(txt))
            except Exception as e:
                print(f"[json] {url}: не разобрать: {e}")
                continue
            print(f"[json] {url}: даты {sorted(str(d) for d in days)}")
            for d, q in days.items():
                if d >= today and d not in merged:
                    merged[d] = q
            if today in merged and tomorrow in merged:
                break
        return normalize_days(merged)
    return source


# ───────────── источник: Yasno API (ДТЕК Київ) ─────────────

YASNO_OFF_TYPES = {"definite", "possible"}                    # NotPlanned = свет есть
YASNO_SKIP_STATUSES = {"waitingforschedule", "emergencyshutdowns"}   # графика нет


def parse_yasno(payload):
    """{"1.1": {"today": {date, status, slots:[{start,end,type}]}, "tomorrow": {...}}, ...}
    start/end — минуты от начала суток. Возвращает {date: {queue: intervals}}."""
    by_date = {}
    for q, info in (payload or {}).items():
        if not re.fullmatch(r"\d+\.\d+", str(q)) or not isinstance(info, dict):
            continue
        for key in ("today", "tomorrow"):
            d = info.get(key)
            if not isinstance(d, dict) or not d.get("date"):
                continue
            try:
                day = datetime.fromisoformat(str(d["date"]).replace("Z", "+00:00")).astimezone(TZ).date()
            except ValueError:
                continue
            if str(d.get("status", "")).lower() in YASNO_SKIP_STATUSES:
                print(f"[yasno] {day} ({q}): статус {d.get('status')} — графика нет")
                continue
            off = []
            for sl in d.get("slots") or []:
                if str(sl.get("type", "")).lower() not in YASNO_OFF_TYPES:
                    continue
                try:
                    s_, e_ = int(sl["start"]), int(sl["end"])
                except (KeyError, TypeError, ValueError):
                    continue
                if 0 <= s_ < e_ <= 1440:
                    off.append((s_, e_))
            by_date.setdefault(day, {})[q] = intervals_from_off(off)
    return {d: qs for d, qs in by_date.items() if len(qs) >= 6}


def make_yasno_source(region, dso):
    def source(today):
        url = YASNO_URL.format(region=region, dso=dso)
        txt = fetch(url, retries=2)
        if not txt:
            return {}
        days = parse_yasno(json.loads(txt))
        print(f"[yasno] {url}: даты {sorted(str(d) for d in days)}")
        return normalize_days(days)
    return source


# ───────────────────────── источник 2: сайт zoe.com.ua ─────────────────────────

def source_site(today):
    html = fetch(URL, retries=2)
    if not html:
        return {}
    with open(DEBUG_FILE, "w", encoding="utf-8") as f:
        f.write(html)
    flat, soup = html_to_text(html)
    blocks = parse_blocks(flat, today)
    if not blocks:
        for link in candidate_links(soup, URL):
            sub = fetch(link, retries=1)
            if sub:
                blocks += parse_blocks(html_to_text(sub)[0], today)
            if blocks:
                break
    days = blocks_to_days(blocks)
    print(f"[site] даты {sorted(str(d) for d in days)}")
    return days


# ───────────────────────── источник 3: Telegram-канал ─────────────────────────

def source_telegram(today):
    html = fetch(TELEGRAM_URL, retries=2)
    if not html:
        return {}
    soup = BeautifulSoup(html, "html.parser")
    posts = []
    for msg in soup.select(".tgme_widget_message"):
        body = msg.select_one(".tgme_widget_message_text")
        if not body:
            continue
        t = msg.select_one(".tgme_widget_message_date time")
        post_day = None
        if t and t.get("datetime"):
            try:
                post_day = datetime.fromisoformat(t["datetime"]).astimezone(TZ).date()
            except ValueError:
                pass
        text = body.get_text(" ", strip=True)
        text = text.replace("–", "-").replace("—", "-").replace("−", "-").replace("\xa0", " ")
        posts.append((post_day, re.sub(r"\s+", " ", text)))

    days = {}
    for post_day, text in reversed(posts):          # новые сообщения важнее старых
        for b in parse_blocks(text, today, base=post_day):
            if len(b["queues"]) < len(QUEUES):      # неполный пост — не берём
                continue
            d = b["date"] or post_day               # нет даты в тексте — день публикации
            if d and d not in days:
                days[d] = full_queues(b["queues"])
    print(f"[telegram] сообщений: {len(posts)}, даты {sorted(str(d) for d in days)}")
    return days


# ───────────────────────── города ─────────────────────────

CITIES = {
    "zaporizhzhia": lambda: [
        ("json", make_json_source([
            "https://raw.githubusercontent.com/milkmann/gpv-zoe-zaporizhzhia/main/data/Zaporizhzhiaoblenergo.json",
            GH_OE + "Zaporizhzhiaoblenergo.json",
        ])),
        ("site", source_site),
        ("telegram", source_telegram),
    ],
    # Київ: Yasno API (ДТЕК КЕМ), запасной — зеркало ДТЕК на GitHub
    "kyiv": lambda: [
        ("yasno", make_yasno_source(25, 902)),
        ("json", make_json_source([GH_BK + "kyiv.json"])),
    ],
    "kharkiv": lambda: [("json", make_json_source([GH_OE + "Kharkivoblenerho.json"]))],
    "odesa": lambda: [("json", make_json_source([GH_BK + "odesa.json"]))],
    "lviv": lambda: [("json", make_json_source([GH_OE + "Lvivoblenerho.json"]))],
}

# Источники, где "завтра = свет весь день" до вечерней публикации означает "ещё нет графика"
PLACEHOLDER_PRONE = {"json", "yasno"}


def is_blank(queues):
    return all(all(iv["status"] == "on" for iv in ivs) for ivs in queues.values())


# ───────────────────────── сборка ─────────────────────────

def build(city="zaporizhzhia", now=None, sources=None, prev_path=None):
    now = now or datetime.now(TZ)
    today = now.date()
    tomorrow = today + timedelta(days=1)
    sources = sources or CITIES[city]()

    found = {}   # date -> (queues, source)
    for name, fn in sources:
        if today in found and tomorrow in found:
            break
        try:
            days = fn(today)
        except Exception as e:                      # один сломанный источник не валит остальные
            print(f"[{city}/{name}] ошибка: {e}")
            continue
        for d, q in days.items():
            if d not in (today, tomorrow) or d in found:
                continue
            if d == tomorrow and name in PLACEHOLDER_PRONE and is_blank(q) and now.hour < 21:
                print(f"[{city}/{name}] завтра без отключений до 21:00 — считаю, что график не опубликован")
                continue
            found[d] = (q, name)

    prev = load_previous(prev_path or os.path.join(DATA_DIR, f"{city}.json"))
    prev_dates = prev.get("dates", {})
    for d in (today, tomorrow):
        if d in found:
            continue
        for key in ("today", "tomorrow"):
            if prev_dates.get(key) != str(d) or not prev.get(key):
                continue
            if key == "tomorrow" and prev.get("tomorrow_missing"):
                continue                    # там була заглушка, а не справжній графік
            found[d] = (prev[key], "previous")
            break

    if today not in found and tomorrow not in found:
        return None

    pick = lambda d: found[d][0] if d in found else None
    queues = sorted({q for qs, _ in found.values() for q in qs}, key=queue_key)
    print(f"[build:{city}] итог:", {str(d): found[d][1] for d in found}, f"очередей: {len(queues)}")
    return {
        "city": city,
        "queues": queues,
        "today": pick(today),
        "tomorrow": pick(tomorrow),
        "tomorrow_missing": tomorrow not in found,
        "dates": {"today": str(today), "tomorrow": str(tomorrow)},
    }


def save(path, data):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def main(argv=None):
    wanted = (argv if argv is not None else sys.argv[1:]) or list(CITIES)
    unknown = [c for c in wanted if c not in CITIES]
    if unknown:
        sys.exit(f"Неизвестный город: {unknown}. Доступные: {list(CITIES)}")
    ok, failed = [], []
    for city in wanted:
        try:
            data = build(city)
        except Exception as e:
            print(f"[{city}] сбой: {e}")
            data = None
        if data is None:
            print(f"::warning::{city}: ни один источник не дал график, файл не изменён")
            failed.append(city)
            continue
        save(os.path.join(DATA_DIR, f"{city}.json"), data)
        if city == "zaporizhzhia":
            save(OUT_FILE, data)            # совместимость со старой версией PWA
        ok.append(city)
    print(f"обновлено: {ok}; без данных: {failed}")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
