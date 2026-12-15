import os
import re
import json
import time
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


# ============================================================
# НАСТРОЙКИ
# ============================================================

STANDUP_URL = "https://standupclubulsk.ru/"
QTICKETS_URL = "https://ulyanovsk.qtickets.events/"
CULTURE_URL = "https://www.culture.ru/afisha/ulyanovskaya-oblast"
TIMEPAD_API_URL = "https://api.timepad.ru/v1/events.json"

# Включить/выключить TimePad Ульяновск
ENABLE_TIMEPAD = True

# Локальный HAR-резерв на случай, если culture.ru недоступен с сервера
HAR_FALLBACK_PATH = "www.culture.ru_Archive [26-12-15 21-45-19].har"

# Сколько страниц Культуры.РФ пробовать, если первый запрос прошёл
CULTURE_MAX_PAGES = 3

BACKEND_URL = "https://astonishing-pastelito-e6e568.netlify.app"
SUPABASE_URL = "https://tgyqyrullvofkezmqrkj.supabase.co"


# ============================================================
# GITHUB SECRETS
# ============================================================

SUPABASE_ANON_KEY = os.environ["SUPABASE_ANON_KEY"]
BACKEND_LOGIN = os.environ["BACKEND_LOGIN"]
BACKEND_PASSWORD = os.environ["BACKEND_PASSWORD"]


# ============================================================
# API
# ============================================================

GET_EVENTS_URL = f"{BACKEND_URL}/api/events"
ADD_EVENT_URL = f"{BACKEND_URL}/api/events"


# ============================================================
# ВРЕМЕННАЯ ЗОНА И СЛОВАРИ
# ============================================================

EVENT_TIMEZONE = ZoneInfo("Europe/Ulyanovsk")

RU_MONTHS = {
    "января": 1, "январь": 1,
    "февраля": 2, "февраль": 2,
    "марта": 3, "март": 3,
    "апреля": 4, "апрель": 4,
    "мая": 5, "май": 5,
    "июня": 6, "июнь": 6,
    "июля": 7, "июль": 7,
    "августа": 8, "август": 8,
    "сентября": 9, "сентябрь": 9,
    "октября": 10, "октябрь": 10,
    "ноября": 11, "ноябрь": 11,
    "декабря": 12, "декабрь": 12,
}

CATEGORY_RULES = [
    ("стендап", ["стендап", "standup", "stand-up", "stand up", "открытый микрофон", "комик"]),
    ("концерт", ["концерт", "фестиваль", "музык", "рок", "джаз", "филармон", "оркестр", "квартет", "песн"]),
    ("спектакль", ["спектакль", "театр", "драм", "комед", "мюзикл", "балет", "опера", "кукол", "постановк"]),
    ("выставка", ["выставк", "экспозиц", "музей", "галере", "картин", "вернисаж"]),
    ("экскурсия", ["экскурс", "прогулк", "квест", "маршрут"]),
    ("кино", ["кино", "показ фильма", "фильм", "мультфильм", "кинопоказ"]),
    ("мастер-класс", ["мастер-класс", "мастер класс", "воркшоп", "практикум"]),
    ("лекция", ["лекц", "встреча", "дискусс", "семинар", "форум", "конференц"]),
    ("спорт", ["спорт", "матч", "турнир", "забег", "чемпионат", "хоккей", "футбол", "волейбол"]),
    ("вечеринка", ["вечеринк", "ночь", "дискотек", "dj", "клуб", "рейв", "тусовк"]),
    ("детям", ["детям", "для детей", "сказк", "ёлка", "елка", "утренник", "малыш"]),
]


def detect_category(title="", raw_genres=None, default="Мероприятие"):
    haystack_parts = []
    if raw_genres:
        haystack_parts.extend([str(g).lower() for g in raw_genres if g])
    if title:
        haystack_parts.append(title.lower())
    haystack = " ".join(haystack_parts)

    for category, keywords in CATEGORY_RULES:
        if any(kw in haystack for kw in keywords):
            return category
    return default


# ============================================================
# АВТОРИЗАЦИЯ
# ============================================================

def get_access_token():
    print("\nАвторизуемся в Supabase...")
    response = requests.post(
        f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
        headers={
            "apikey": SUPABASE_ANON_KEY,
            "Content-Type": "application/json"
        },
        json={
            "email": BACKEND_LOGIN,
            "password": BACKEND_PASSWORD
        },
        timeout=20
    )

    if response.status_code != 200:
        print("\nОШИБКА АВТОРИЗАЦИИ")
        print("HTTP:", response.status_code)
        print("Ответ:", response.text)
        response.raise_for_status()

    data = response.json()
    access_token = data.get("access_token")
    if not access_token:
        raise Exception("Supabase не вернул access_token")

    print("Авторизация успешна.")
    return access_token


# ============================================================
# ПОЛУЧЕНИЕ САЙТА
# ============================================================

def get_source_html(url, label="сайт", timeout=25):
    print(f"\nПолучаем {label}: {url}")
    response = requests.get(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 "
                "(KHTML, like Gecko) "
                "Chrome/138.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
            "Connection": "keep-alive",
        },
        timeout=timeout
    )
    response.raise_for_status()
    print("Страница успешно получена.")
    return response.text


# ============================================================
# ОЧИСТКА ТЕКСТА, ЦЕНЫ И ДАТ
# ============================================================

def clean_text(text):
    if not text:
        return None
    text = text.replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_price(text):
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return int(text)
    text = clean_text(str(text))
    if not text:
        return None
    if "бесплатно" in text.lower():
        return 0
    match = re.search(r"(\d+(?:[.,]\d+)?)", text)
    if not match:
        return None
    value = match.group(1).replace(",", ".")
    try:
        return int(float(value))
    except ValueError:
        return None


def to_utc_iso(local_dt):
    local_dt = local_dt.replace(tzinfo=EVENT_TIMEZONE)
    utc_dt = local_dt.astimezone(timezone.utc)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%S+00:00")


def normalize_iso_string(iso_str):
    if not iso_str:
        return None
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=EVENT_TIMEZONE)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    except ValueError:
        return None


# ============================================================
# НОРМАЛИЗАЦИЯ КАРТИНОК
# ============================================================

def normalize_image_url(image_url, base_url=STANDUP_URL):
    if not image_url:
        return None
    image_url = image_url.strip()
    if image_url.startswith("//"):
        image_url = "https:" + image_url
    elif image_url.startswith("/"):
        image_url = base_url.rstrip("/") + image_url

    image_url = re.sub(r"/-/resize/\d+x/", "/-/resize/720x/", image_url)
    return image_url


def extract_image_from_container(container, base_url):
    if not container:
        return None

    img = container.find("img")
    if img:
        raw_src = (
            img.get("data-original")
            or img.get("data-src")
            or img.get("data-lazy-src")
            or img.get("data-original-image")
            or img.get("src")
        )
        norm = normalize_image_url(raw_src, base_url)
        if norm and "logo" not in norm.lower() and "favicon" not in norm.lower():
            return norm

    for el in [container, *container.find_all(style=True)]:
        style = el.get("style", "")
        m = re.search(r"background-image\s*:\s*url\(['\"]?([^'\")]+)['\"]?\)", style, re.I)
        if m:
            norm = normalize_image_url(m.group(1), base_url)
            if norm and "logo" not in norm.lower():
                return norm

    return None


# ============================================================
# ПАРСЕР 1: STAND UP КЛУБ
# ============================================================

def convert_date_standup(date_text, time_text):
    if not date_text or not time_text:
        return None

    date_text = clean_text(date_text)
    time_text = clean_text(time_text)

    match = re.search(r"(\d{1,2})[./-](\d{1,2})", date_text)
    time_match = re.search(r"(\d{1,2}):(\d{2})", time_text)
    if not match or not time_match:
        return None

    day = int(match.group(1))
    month = int(match.group(2))
    hour = int(time_match.group(1))
    minute = int(time_match.group(2))
    now_local = datetime.now(EVENT_TIMEZONE)
    year = now_local.year + 1 if month < now_local.month else now_local.year

    try:
        return to_utc_iso(datetime(year, month, day, hour, minute))
    except ValueError:
        return None


def make_external_id_standup(url):
    if not url:
        return None
    match = re.search(r"(ticketsteam-\d+@\d+)", url)
    return match.group(1) if match else None


def find_date_standup(texts):
    for text in texts:
        match = re.search(r"\b\d{1,2}[./-]\d{1,2}\b", text)
        if match:
            return match.group(0)
    return None


def find_time_standup(texts):
    for text in texts:
        match = re.search(r"\b\d{1,2}:\d{2}\b", text)
        if match:
            return match.group(0)
    return None


def find_price_standup(texts):
    for text in texts:
        lower = text.lower()
        if "₽" in text or "руб" in lower:
            price = normalize_price(text)
            if price is not None:
                return price
    return None


def find_title_standup(texts, date_text, time_text):
    candidates = []
    for text in texts:
        lower = text.lower()
        if date_text and date_text in text:
            continue
        if time_text and time_text in text:
            continue
        if "₽" in text or "руб" in lower:
            continue
        if "купить билет" in lower or "билет" in lower:
            continue
        if len(text) < 2:
            continue
        candidates.append(text)
    return candidates[-1] if candidates else None


def find_event_blocks_standup(soup):
    groups = {}
    for link in soup.find_all("a", href=True):
        href = link.get("href", "").strip()
        if "ticketsteam-" not in href and "afisha.yandex.ru" not in href:
            continue

        external_id = make_external_id_standup(href)
        if not external_id:
            continue

        if external_id not in groups:
            groups[external_id] = {
                "external_id": external_id,
                "ticket_url": href,
                "texts": [],
                "links": [],
                "image_url": None,
            }

        value = clean_text(link.get_text(" ", strip=True))
        if value:
            groups[external_id]["texts"].append(value)

        groups[external_id]["links"].append(link)
        image_url = extract_image_from_container(link, STANDUP_URL)
        if image_url:
            groups[external_id]["image_url"] = image_url

    print(f"\n[StandUp] Уникальных мероприятий: {len(groups)}")
    return list(groups.values())


def parse_event_standup(event_group):
    texts = event_group.get("texts", [])
    ticket_url = event_group.get("ticket_url")
    external_id = event_group.get("external_id")
    image_url = event_group.get("image_url")

    if not texts or not external_id:
        return None

    date_text = find_date_standup(texts)
    time_text = find_time_standup(texts)
    price = find_price_standup(texts)
    title = find_title_standup(texts, date_text, time_text)
    start_date = convert_date_standup(date_text, time_text)

    if not title or not start_date or not image_url:
        return None

    return {
        "title": title,
        "description": "Мероприятие Stand Up клуба",
        "status": "approved",
        "start_date": start_date,
        "end_date": None,
        "price": price,
        "image_url": image_url,
        "source_url": "https://t.me/ul_standup",
        "source": "standupclub",
        "broadcaster": "Stand Up клуб. Ульяновск.",
        "broadcaster_url": ticket_url,
        "age": 18,
        "type": "стендап",
        "address": "Ульяновск",
        "external_id": external_id,
        "warning": "Проверьте источник! Мероприятие может быть отменено",
        "source2": "standupclubulsk",
        "source2_url": STANDUP_URL,
    }


def parse_events_standup(html):
    soup = BeautifulSoup(html, "html.parser")
    blocks = find_event_blocks_standup(soup)
    events = []
    seen_ids = set()
    for block in blocks:
        try:
            event = parse_event_standup(block)
            if event and event["external_id"] not in seen_ids:
                seen_ids.add(event["external_id"])
                events.append(event)
        except Exception as error:
            print(f"Ошибка обработки StandUp: {error}")
    return events


# ============================================================
# ПАРСЕР 2: QTICKETS УЛЬЯНОВСК
# ============================================================

def make_external_id_qtickets(url, title=""):
    if url:
        m = re.search(r"/(?:event|events)/(\d+)", url)
        if m:
            return f"qtickets-{m.group(1)}"
        m2 = re.search(r"[?&]id=(\d+)", url)
        if m2:
            return f"qtickets-{m2.group(1)}"
        slug_match = re.search(r"qtickets\.(?:events|ru)/([^/?#]+)", url)
        if slug_match and slug_match.group(1):
            return f"qtickets-{slug_match.group(1)[:60]}"

    if title:
        slug = re.sub(r"[^a-zа-яё0-9]+", "-", title.lower()).strip("-")
        return f"qtickets-{slug[:60]}"
    return None


def parse_qtickets_datetime(text):
    if not text:
        return None
    text = clean_text(text)

    m_iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{1,2}):(\d{2}))?", text)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        h = int(m_iso.group(4)) if m_iso.group(4) else 19
        mi = int(m_iso.group(5)) if m_iso.group(5) else 0
        try:
            return to_utc_iso(datetime(y, mo, d, h, mi))
        except ValueError:
            pass

    m_num = re.search(r"\b(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?\b", text)
    if m_num:
        d, mo = int(m_num.group(1)), int(m_num.group(2))
        now_local = datetime.now(EVENT_TIMEZONE)
        if m_num.group(3):
            y = int(m_num.group(3))
            if y < 100:
                y += 2000
        else:
            y = now_local.year + 1 if mo < now_local.month else now_local.year

        m_t = re.search(r"\b(\d{1,2}):(\d{2})\b", text)
        h = int(m_t.group(1)) if m_t else 19
        mi = int(m_t.group(2)) if m_t else 0
        try:
            return to_utc_iso(datetime(y, mo, d, h, mi))
        except ValueError:
            pass

    m_ru = re.search(r"\b(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?\b", text.lower())
    if m_ru and m_ru.group(2) in RU_MONTHS:
        d = int(m_ru.group(1))
        mo = RU_MONTHS[m_ru.group(2)]
        now_local = datetime.now(EVENT_TIMEZONE)
        y = int(m_ru.group(3)) if m_ru.group(3) else (
            now_local.year + 1 if mo < now_local.month else now_local.year
        )
        m_t = re.search(r"\b(\d{1,2}):(\d{2})\b", text)
        h = int(m_t.group(1)) if m_t else 19
        mi = int(m_t.group(2)) if m_t else 0
        try:
            return to_utc_iso(datetime(y, mo, d, h, mi))
        except ValueError:
            pass

    return None


def find_event_candidates_qtickets(soup):
    candidates = []
    seen_keys = set()

    card_selectors = ["[class*='event']", "[class*='card']", "[class*='afisha']", ".item", "article"]
    cards = []
    for sel in card_selectors:
        for el in soup.select(sel):
            classes = " ".join(el.get("class", [])).lower()
            if any(bad in classes for bad in ["filter", "calendar", "city", "search", "header", "footer", "modal"]):
                continue
            link = el.find("a", href=True)
            if not link:
                continue
            href = link["href"].strip()
            if not href or href.startswith("#") or href.startswith("javascript:"):
                continue
            if re.search(r"https?://(?!ulyanovsk\.)[^/]+\.qtickets\.events", href):
                continue
            if "qtickets" in href or href.startswith("/"):
                key = (href, clean_text(el.get_text(" ", strip=True)) or "")[:120]
                if key not in seen_keys:
                    seen_keys.add(key)
                    cards.append((el, href))

    if cards:
        return cards

    content = soup.select_one("#content") or soup
    for link in content.find_all("a", href=True):
        href = link["href"].strip()
        if not href or href.startswith("#") or href.startswith("javascript:"):
            continue
        if re.search(r"https?://(?!ulyanovsk\.)[^/]+\.qtickets\.events", href):
            continue
        if href.rstrip("/") == "https://ulyanovsk.qtickets.events" or href == "/":
            continue
        parent = link.parent
        container = parent.parent if (parent and parent.parent) else (parent or link)
        key = (href, clean_text(container.get_text(" ", strip=True)) or "")[:120]
        if key not in seen_keys:
            seen_keys.add(key)
            candidates.append((container, href))

    return candidates


def parse_event_qtickets(container, raw_href):
    ticket_url = raw_href
    if ticket_url.startswith("/"):
        ticket_url = QTICKETS_URL.rstrip("/") + ticket_url

    image_url = extract_image_from_container(container, QTICKETS_URL)
    if not image_url and container.parent:
        image_url = extract_image_from_container(container.parent, QTICKETS_URL)

    texts = []
    for el in container.find_all(["h1", "h2", "h3", "h4", "p", "span", "div", "a"]):
        if el.find(["h1", "h2", "h3", "h4", "div", "ul"]):
            continue
        t = clean_text(el.get_text(" ", strip=True))
        if t and len(t) >= 2 and t not in texts:
            texts.append(t)

    full_text = clean_text(container.get_text(" ", strip=True)) or ""

    date_attr = (
        container.get("data-date-from")
        or container.get("data-date")
        or container.get("data-start")
    )
    start_date = parse_qtickets_datetime(date_attr) or parse_qtickets_datetime(full_text)

    price = None
    for t in reversed(texts):
        if "₽" in t or "руб" in t.lower() or "от " in t.lower():
            price = normalize_price(t)
            if price is not None:
                break

    title = None
    heading = container.find(["h2", "h3", "h4"])
    if heading:
        h_text = clean_text(heading.get_text(" ", strip=True))
        if h_text and len(h_text) >= 2:
            title = h_text

    if not title:
        for t in texts:
            low = t.lower()
            if "₽" in t or "руб" in low or "купить" in low or "билет" in low:
                continue
            if re.fullmatch(r"\d{1,2}[./-]\d{1,2}(?:[./-]\d{2,4})?", t):
                continue
            if re.fullmatch(r"\d{1,2}:\d{2}", t):
                continue
            if len(t) >= 3:
                title = t
                break

    external_id = make_external_id_qtickets(ticket_url, title or "")
    if not external_id or not title or not start_date or not image_url:
        return None

    category = detect_category(title=title, raw_genres=texts, default="Мероприятие")

    return {
        "title": title,
        "description": "Мероприятие с Qtickets Ульяновск",
        "status": "approved",
        "start_date": start_date,
        "end_date": None,
        "price": price,
        "image_url": image_url,
        "source_url": QTICKETS_URL,
        "source": "qtickets",
        "broadcaster": "Qtickets Афиша",
        "broadcaster_url": ticket_url,
        "age": None,
        "type": category,
        "address": "Ульяновск",
        "external_id": external_id,
        "warning": "Проверьте источник! Мероприятие может быть отменено",
        "source2": "qtickets_ulyanovsk",
        "source2_url": QTICKETS_URL,
    }


def parse_events_qtickets(html):
    soup = BeautifulSoup(html, "html.parser")
    candidates = find_event_candidates_qtickets(soup)
    print(f"\n[Qtickets] Кандидатов найдено: {len(candidates)}")

    events = []
    seen_ids = set()
    for container, href in candidates:
        try:
            event = parse_event_qtickets(container, href)
            if event and event["external_id"] not in seen_ids:
                seen_ids.add(event["external_id"])
                events.append(event)
        except Exception as error:
            print(f"Ошибка обработки Qtickets: {error}")

    return events


# ============================================================
# ПАРСЕР 3: КУЛЬТУРА.РФ (БЫСТРЫЙ ЗАПРОС + FALLBACK НА HAR)
# ============================================================

def parse_events_culture_page(html):
    soup = BeautifulSoup(html, "html.parser")
    next_script = soup.find("script", id="__NEXT_DATA__")
    if not next_script or not next_script.string:
        return [], 1

    data = json.loads(next_script.string)
    events_block = data.get("props", {}).get("pageProps", {}).get("events", {})
    items = events_block.get("items", [])
    total_pages = events_block.get("pagination", {}).get("total", 1)

    parsed = []
    for item in items:
        try:
            event_id = item.get("_id")
            slug = item.get("name", "")
            title = clean_text(item.get("title"))
            if not event_id or not title:
                continue

            card_schedule = item.get("cardSchedule") or {}
            start_date = normalize_iso_string(card_schedule.get("primaryDate"))
            end_date = normalize_iso_string(item.get("seanceEndDate"))
            if not start_date:
                continue

            thumb = item.get("thumbnailFile") or {}
            public_id = thumb.get("publicId")
            image_url = f"https://cdn.culture.ru/images/{public_id}" if public_id else None
            if not image_url:
                continue

            price_obj = item.get("price") or {}
            price = normalize_price(price_obj.get("min"))

            place = item.get("selectedLocalePlace") or item.get("nearestSeancePlace") or {}
            place_title = clean_text(place.get("title") or item.get("topPlaceTitle"))
            address = clean_text(place.get("address")) or "Ульяновск"

            genres = [g.get("title") for g in (item.get("genres") or []) if g.get("title")]
            tags = [t.get("title") for t in (item.get("tags") or []) if t.get("title")]
            category = detect_category(title=title, raw_genres=genres + tags, default="Мероприятие")

            age = item.get("ageRestriction")
            if age is not None:
                try:
                    age = int(age)
                except (ValueError, TypeError):
                    age = None

            event_url = f"https://www.culture.ru/events/{event_id}/{slug}?location=ulyanovskaya-oblast"
            description_parts = []
            if place_title:
                description_parts.append(f"Место проведения: {place_title}.")
            if genres:
                description_parts.append(f"Жанр: {', '.join(genres)}.")
            if item.get("isPushkinsCard"):
                description_parts.append("Доступно по Пушкинской карте.")
            description = " ".join(description_parts) or "Культурное событие из афиши Культура.РФ"

            parsed.append({
                "title": title,
                "description": description,
                "status": "approved",
                "start_date": start_date,
                "end_date": end_date,
                "price": price,
                "image_url": image_url,
                "source_url": CULTURE_URL,
                "source": "cultureru",
                "broadcaster": place_title or "Культура.РФ",
                "broadcaster_url": event_url,
                "age": age,
                "type": category,
                "address": address,
                "external_id": f"cultureru-{event_id}",
                "warning": "Проверьте источник! Мероприятие может быть отменено",
                "source2": "culture_ru_ulyanovsk",
                "source2_url": CULTURE_URL,
            })
        except Exception as error:
            print(f"Ошибка обработки карточки Culture.ru: {error}")

    return parsed, total_pages


def find_har_file(preferred_path=HAR_FALLBACK_PATH):
    if preferred_path and os.path.exists(preferred_path):
        return preferred_path
    for name in os.listdir("."):
        if name.endswith(".har") and "culture" in name.lower():
            return name
    return None


def load_culture_from_har():
    har_path = find_har_file()
    if not har_path:
        return []
    with open(har_path, "r", encoding="utf-8") as f:
        har = json.load(f)

    events = []
    seen_ids = set()
    for entry in har.get("log", {}).get("entries", []):
        url = entry.get("request", {}).get("url", "")
        mime = entry.get("response", {}).get("content", {}).get("mimeType", "")
        body = entry.get("response", {}).get("content", {}).get("text", "")
        if "culture.ru/afisha" in url and "html" in mime and body:
            parsed, _ = parse_events_culture_page(body)
            for ev in parsed:
                if ev["external_id"] not in seen_ids:
                    seen_ids.add(ev["external_id"])
                    events.append(ev)
    if events:
        print(f"[Culture.ru] Загружено из HAR-резерва ({har_path}): {len(events)} событий")
    return events


def fetch_events_culture(max_pages=CULTURE_MAX_PAGES):
    all_culture = []
    seen_ids = set()

    for page in range(1, max_pages + 1):
        url = CULTURE_URL if page == 1 else f"{CULTURE_URL}?page={page}"
        try:
            html = get_source_html(url, f"Культура.РФ (стр. {page})", timeout=(4, 8))
        except Exception as err:
            print(f"[Culture.ru] Недоступно с текущего IP ({err})")
            if page == 1:
                return load_culture_from_har()
            break

        page_events, total_pages = parse_events_culture_page(html)
        for ev in page_events:
            if ev["external_id"] not in seen_ids:
                seen_ids.add(ev["external_id"])
                all_culture.append(ev)

        print(f"[Culture.ru] Страница {page}/{total_pages}: получено {len(page_events)} событий")
        if page >= total_pages:
            break
        time.sleep(0.5)

    return all_culture


# ============================================================
# ПАРСЕР 4: TIMEPAD УЛЬЯНОВСК
# ============================================================

def fetch_events_timepad(limit=30):
    print("\nПолучаем события TimePad (Ульяновск)...")
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    resp = requests.get(
        TIMEPAD_API_URL,
        params={
            "city": "Ульяновск",
            "starts_at_min": now_iso,
            "limit": limit,
            "sort": "+starts_at",
            "fields": "id,name,starts_at,ends_at,url,poster_image,location,category,ad_status",
        },
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=15,
    )
    resp.raise_for_status()
    items = resp.json().get("values", [])

    events = []
    seen_ids = set()
    for item in items:
        try:
            tp_id = item.get("id")
            title = clean_text(item.get("name"))
            start_date = normalize_iso_string(item.get("starts_at"))
            end_date = normalize_iso_string(item.get("ends_at"))
            poster = (item.get("poster_image") or {}).get("default_url")
            url = item.get("url")
            if not tp_id or not title or not start_date or not poster:
                continue

            ext_id = f"timepad-{tp_id}"
            if ext_id in seen_ids:
                continue
            seen_ids.add(ext_id)

            loc = item.get("location") or {}
            address = clean_text(loc.get("address")) or "Ульяновск"
            cat_name = ((item.get("category") or {}).get("name")) or ""
            category = detect_category(title=title, raw_genres=[cat_name], default="Мероприятие")

            events.append({
                "title": title,
                "description": f"Событие на TimePad ({cat_name or 'Ульяновск'})",
                "status": "approved",
                "start_date": start_date,
                "end_date": end_date,
                "price": None,
                "image_url": poster,
                "source_url": "https://ulyanovsk.timepad.ru/",
                "source": "timepad",
                "broadcaster": "TimePad Ульяновск",
                "broadcaster_url": url,
                "age": None,
                "type": category,
                "address": address,
                "external_id": ext_id,
                "warning": "Проверьте источник! Мероприятие может быть отменено",
                "source2": "timepad_ulyanovsk",
                "source2_url": "https://ulyanovsk.timepad.ru/",
            })
        except Exception as err:
            print(f"Ошибка обработки TimePad: {err}")

    print(f"[TimePad] Валидных событий: {len(events)}")
    return events


# ============================================================
# ПОЛУЧЕНИЕ СУЩЕСТВУЮЩИХ МЕРОПРИЯТИЙ И ДОБАВЛЕНИЕ
# ============================================================

def get_existing_events(access_token):
    print("\nПолучаем мероприятия из backend...")
    response = requests.get(
        GET_EVENTS_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20
    )

    if response.status_code == 401:
        print("\nBACKEND ВЕРНУЛ 401.")
        print("Проверь BACKEND_LOGIN, BACKEND_PASSWORD и Supabase token.")
        print(response.text)

    response.raise_for_status()
    data = response.json()
    if not isinstance(data, list):
        raise Exception("Backend вернул неожиданный формат:\n" + str(data))

    print(f"В backend найдено: {len(data)}")
    return data


def get_existing_external_ids(existing_events):
    external_ids = set()
    for event in existing_events:
        external_id = event.get("external_id")
        if external_id:
            external_ids.add(str(external_id))
    return external_ids


def add_event(event, access_token):
    response = requests.post(
        ADD_EVENT_URL,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json"
        },
        json=event,
        timeout=20
    )

    if response.status_code not in (200, 201):
        print("\nОШИБКА ДОБАВЛЕНИЯ")
        print("HTTP:", response.status_code)
        print("Ответ:", response.text)
        response.raise_for_status()

    return response.json()


# ============================================================
# MAIN
# ============================================================

def main():
    print("=" * 60)
    print("ПАРСЕР МЕРОПРИЯТИЙ (STAND UP + QTICKETS + КУЛЬТУРА.РФ + TIMEPAD)")
    print("=" * 60)

    all_events = []
    seen_batch_ids = set()

    # 1. Stand Up клуб
    try:
        standup_html = get_source_html(STANDUP_URL, "сайт Stand Up клуба")
        for ev in parse_events_standup(standup_html):
            if ev["external_id"] not in seen_batch_ids:
                seen_batch_ids.add(ev["external_id"])
                all_events.append(ev)
    except Exception as error:
        print(f"\nОшибка получения/парсинга Stand Up клуба: {error}")

    # 2. Qtickets Ульяновск
    try:
        qtickets_html = get_source_html(QTICKETS_URL, "сайт Qtickets Ульяновск")
        for ev in parse_events_qtickets(qtickets_html):
            if ev["external_id"] not in seen_batch_ids:
                seen_batch_ids.add(ev["external_id"])
                all_events.append(ev)
    except Exception as error:
        print(f"\nОшибка получения/парсинга Qtickets: {error}")

    # 3. Культура.РФ (с быстрым таймаутом и fallback на HAR)
    try:
        for ev in fetch_events_culture(max_pages=CULTURE_MAX_PAGES):
            if ev["external_id"] not in seen_batch_ids:
                seen_batch_ids.add(ev["external_id"])
                all_events.append(ev)
    except Exception as error:
        print(f"\nОшибка получения/парсинга Культура.РФ: {error}")

    # 4. TimePad Ульяновск
    if ENABLE_TIMEPAD:
        try:
            for ev in fetch_events_timepad():
                if ev["external_id"] not in seen_batch_ids:
                    seen_batch_ids.add(ev["external_id"])
                    all_events.append(ev)
        except Exception as error:
            print(f"\nОшибка получения/парсинга TimePad: {error}")

    print(f"\nВсего распознано валидных мероприятий: {len(all_events)}")
    for event in all_events:
        print(
            f"- [{event.get('source')}] [{event.get('type')}] "
            f"{event.get('start_date')} | "
            f"{event.get('title')} | "
            f"price={event.get('price')} | "
            f"external_id={event.get('external_id')}"
        )

    # 5. Авторизация и сверка с уже существующими в БД
    access_token = get_access_token()
    existing_events = get_existing_events(access_token)
    existing_external_ids = get_existing_external_ids(existing_events)
    print(f"\nУже известных external_id: {len(existing_external_ids)}")

    new_events = []
    for event in all_events:
        external_id = str(event.get("external_id"))
        if external_id in existing_external_ids:
            print(f"УЖЕ СУЩЕСТВУЕТ: {event['title']} | {external_id}")
        else:
            print(
                f"НОВОЕ: [{event['type']}] {event['title']} | "
                f"{event['start_date']} | external_id={external_id}"
            )
            new_events.append(event)

    # 6. Добавление только новых мероприятий
    print(f"\nНовых мероприятий к добавлению: {len(new_events)}")
    if not new_events:
        print("\nНовых мероприятий нет.")
        return

    added = 0
    for event in new_events:
        try:
            result = add_event(event, access_token)
            added += 1
            existing_external_ids.add(str(event["external_id"]))
            print(f"\n✓ Добавлено: {event['title']} ({event['external_id']})")
            if isinstance(result, dict) and "id" in result:
                print(f"  ID backend: {result['id']}")
        except Exception as error:
            print(f"\n✗ Ошибка добавления {event['title']}: {error}")

    print("\n" + "=" * 60)
    print(f"ГОТОВО. Добавлено: {added}")
    print("=" * 60)


if __name__ == "__main__":
    main()
