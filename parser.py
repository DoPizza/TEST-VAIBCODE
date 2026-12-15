import os
import re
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
# ВРЕМЕННАЯ ЗОНА
# ============================================================

# Ульяновск = UTC+4.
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

def get_source_html(url, label="сайт"):
    print(f"\nПолучаем {label}: {url}")
    response = requests.get(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 "
                "(KHTML, like Gecko) "
                "Chrome/138.0 Safari/537.36"
            )
        },
        timeout=30
    )
    response.raise_for_status()
    print("Страница успешно получена.")
    return response.text


# ============================================================
# ОЧИСТКА ТЕКСТА И ЦЕНЫ
# ============================================================

def clean_text(text):
    if not text:
        return None
    text = text.replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_price(text):
    if not text:
        return None
    text = clean_text(text)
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
        # Отсекаем логотип/иконки, если вдруг попались
        if norm and "logo" not in norm.lower() and "favicon" not in norm.lower():
            return norm

    # Если картинка задана через style="background-image: url(...)"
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
    year = datetime.now(EVENT_TIMEZONE).year

    try:
        return to_utc_iso(datetime(year, month, day, hour, minute))
    except ValueError:
        return None


def make_external_id_standup(url):
    if not url:
        return None
    match = re.search(r"(ticketsteam-\d+@\d+)", url)
    return match.group(1) if match else None


def get_block_texts_standup(block):
    elements = block.select(".tn-elem")
    if not elements:
        text = clean_text(block.get_text(" ", strip=True))
        return [text] if text else []

    texts = []
    for element in elements:
        text = clean_text(element.get_text(" ", strip=True))
        if text:
            texts.append(text)
    return texts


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
    for external_id, event in groups.items():
        print(f"ИЗОБРАЖЕНИЕ: {external_id} | {event['image_url'] or 'НЕ НАЙДЕНО'}")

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
    print(f"\n[StandUp] Блоков мероприятий найдено: {len(blocks)}")

    events = []
    seen_ids = set()
    for block in blocks:
        try:
            event = parse_event_standup(block)
            if not event:
                print("Пропущено мероприятие StandUp: не удалось определить название/дату/картинку.")
                continue
            ext_id = event["external_id"]
            if ext_id not in seen_ids:
                seen_ids.add(ext_id)
                events.append(event)
        except Exception as error:
            print(f"Ошибка обработки StandUp: {error}")

    return events


# ============================================================
# ПАРСЕР 2: QTICKETS УЛЬЯНОВСК
# ============================================================

def make_external_id_qtickets(url, title=""):
    if url:
        # Ищем ID события в URL (например /event/12345 или /12345)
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
    """
    Пробует извлечь дату и время из текста карточки/атрибутов.
    Если время не указано, по умолчанию ставит 19:00 по Ульяновску.
    """
    if not text:
        return None
    text = clean_text(text)

    # 1. Формат YYYY-MM-DD HH:MM
    m_iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{1,2}):(\d{2}))?", text)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        h = int(m_iso.group(4)) if m_iso.group(4) else 19
        mi = int(m_iso.group(5)) if m_iso.group(5) else 0
        try:
            return to_utc_iso(datetime(y, mo, d, h, mi))
        except ValueError:
            pass

    # 2. Формат DD.MM.YYYY или DD.MM [HH:MM]
    m_num = re.search(r"\b(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?\b", text)
    if m_num:
        d, mo = int(m_num.group(1)), int(m_num.group(2))
        now_local = datetime.now(EVENT_TIMEZONE)
        if m_num.group(3):
            y = int(m_num.group(3))
            if y < 100:
                y += 2000
        else:
            # Если месяц меньше текущего (например январь в декабре), берём следующий год
            y = now_local.year + 1 if mo < now_local.month else now_local.year

        m_t = re.search(r"\b(\d{1,2}):(\d{2})\b", text)
        h = int(m_t.group(1)) if m_t else 19
        mi = int(m_t.group(2)) if m_t else 0
        try:
            return to_utc_iso(datetime(y, mo, d, h, mi))
        except ValueError:
            pass

    # 3. Формат «12 декабря [2026] [19:00]»
    m_ru = re.search(
        r"\b(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?\b",
        text.lower()
    )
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
    """
    Ищет карточки или ссылки на мероприятия на странице города Qtickets,
    отсекая ссылки на другие города (например moscow.qtickets.events) и служебные ссылки.
    """
    candidates = []
    seen_keys = set()

    card_selectors = [
        "[class*='event']",
        "[class*='card']",
        "[class*='afisha']",
        ".item",
        "article",
    ]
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
        "type": "Мероприятие",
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
            if not event:
                continue
            ext_id = event["external_id"]
            if ext_id not in seen_ids:
                seen_ids.add(ext_id)
                events.append(event)
        except Exception as error:
            print(f"Ошибка обработки Qtickets: {error}")

    return events


# ============================================================
# ПАРСЕР 3: КУЛЬТУРА.РФ (УЛЬЯНОВСКАЯ ОБЛАСТЬ)
# ============================================================

def make_external_id_culture(url, title=""):
    if url:
        m = re.search(r"/events?/(\d+)", url)
        if m:
            return f"culture-{m.group(1)}"
        m_tail = re.search(r"-(\d{4,})(?:[/?#]|$)", url)
        if m_tail:
            return f"culture-{m_tail.group(1)}"
        slug = re.sub(r"^https?://(?:www\.)?culture\.ru", "", url).strip("/")
        if slug:
            safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", slug).strip("-")
            if safe_slug:
                return f"culture-{safe_slug[:60]}"

    if title:
        slug = re.sub(r"[^a-zа-яё0-9]+", "-", title.lower()).strip("-")
        return f"culture-{slug[:60]}"
    return None


def parse_culture_datetime(text):
    """
    Извлекает дату и время из текста карточки «Культура.РФ».
    Если время не указано — подставляет 18:00 по Ульяновску.
    """
    if not text:
        return None
    text = clean_text(text)

    # ISO формат
    m_iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{1,2}):(\d{2}))?", text)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        h = int(m_iso.group(4)) if m_iso.group(4) else 18
        mi = int(m_iso.group(5)) if m_iso.group(5) else 0
        try:
            return to_utc_iso(datetime(y, mo, d, h, mi))
        except ValueError:
            pass

    now_local = datetime.now(EVENT_TIMEZONE)

    # Формат «18 декабря [2026]»
    m_ru = re.search(r"\b(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?\b", text.lower())
    if m_ru and m_ru.group(2) in RU_MONTHS:
        d = int(m_ru.group(1))
        mo = RU_MONTHS[m_ru.group(2)]
        y = int(m_ru.group(3)) if m_ru.group(3) else (
            now_local.year + 1 if mo < now_local.month else now_local.year
        )
        m_t = re.search(r"\b(\d{1,2}):(\d{2})\b", text)
        h = int(m_t.group(1)) if m_t else 18
        mi = int(m_t.group(2)) if m_t else 0
        try:
            return to_utc_iso(datetime(y, mo, d, h, mi))
        except ValueError:
            pass

    # Формат DD.MM[.YYYY]
    m_num = re.search(r"\b(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?\b", text)
    if m_num:
        d, mo = int(m_num.group(1)), int(m_num.group(2))
        if m_num.group(3):
            y = int(m_num.group(3))
            if y < 100:
                y += 2000
        else:
            y = now_local.year + 1 if mo < now_local.month else now_local.year
        m_t = re.search(r"\b(\d{1,2}):(\d{2})\b", text)
        h = int(m_t.group(1)) if m_t else 18
        mi = int(m_t.group(2)) if m_t else 0
        try:
            return to_utc_iso(datetime(y, mo, d, h, mi))
        except ValueError:
            pass

    return None


def parse_age_culture(text):
    if not text:
        return None
    m = re.search(r"\b(0|6|12|16|18)\+", text)
    return int(m.group(1)) if m else None


def find_event_candidates_culture(soup):
    """
    Собирает карточки и ссылки на мероприятия с афиши «Культура.РФ»,
    исключая разделы навигации, подборок и футера.
    """
    candidates = []
    seen = set()

    skip_paths = (
        "/afisha",
        "/institutions",
        "/objects",
        "/movies",
        "/books",
        "/podcasts",
        "/persons",
        "/collections",
        "/news",
        "/articles",
    )

    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if not href or href.startswith("#") or href.startswith("javascript:"):
            continue

        full_url = href if href.startswith("http") else ("https://www.culture.ru" + ("/" + href.lstrip("/")))
        if "culture.ru" not in full_url:
            continue

        path = re.sub(r"^https?://(?:www\.)?culture\.ru", "", full_url).split("?")[0]
        if not path or path == "/":
            continue
        if any(path.rstrip("/") == p for p in skip_paths):
            continue
        if "/events/" not in path and not re.search(r"-\d{4,}$", path):
            continue

        container = link
        for _ in range(3):
            parent = container.parent
            if not parent or parent.name in ("body", "main", "html"):
                break
            if parent.find("img") or parent.name in ("article", "li", "div"):
                container = parent
            if len(parent.find_all("a", href=True)) > 4:
                break

        key = (full_url, (clean_text(container.get_text(" ", strip=True)) or "")[:100])
        if key not in seen:
            seen.add(key)
            candidates.append((container, full_url))

    return candidates


def parse_event_culture(container, event_url):
    image_url = extract_image_from_container(container, "https://www.culture.ru")
    if not image_url and container.parent:
        image_url = extract_image_from_container(container.parent, "https://www.culture.ru")

    full_text = clean_text(container.get_text(" ", strip=True)) or ""
    start_date = parse_culture_datetime(full_text)

    price = None
    if re.search(r"\bбесплатно\b", full_text.lower()):
        price = 0
    else:
        m_price = re.search(r"(?:от\s*)?(\d[\d\s]{0,6})\s*(?:₽|руб)", full_text.lower())
        if m_price:
            price = normalize_price(m_price.group(1))

    age = parse_age_culture(full_text)

    title = None
    heading = container.find(["h1", "h2", "h3", "h4"])
    if heading:
        h_text = clean_text(heading.get_text(" ", strip=True))
        if h_text and len(h_text) >= 3:
            title = h_text

    if not title:
        for a in container.find_all("a", href=True):
            if a.get("href") and event_url.endswith(a["href"].lstrip("/")):
                t = clean_text(a.get_text(" ", strip=True))
                if t and len(t) >= 3 and not re.fullmatch(r"\d{1,2}\s+[а-яё]+", t.lower()):
                    title = t
                    break

    if not title:
        return None

    external_id = make_external_id_culture(event_url, title)
    if not external_id or not start_date or not image_url:
        return None

    address = "Ульяновская область"
    if "ульяновск" in full_text.lower():
        address = "Ульяновск"

    return {
        "title": title,
        "description": "Мероприятие с портала «Культура.РФ»",
        "status": "approved",
        "start_date": start_date,
        "end_date": None,
        "price": price,
        "image_url": image_url,
        "source_url": CULTURE_URL,
        "source": "culture",
        "broadcaster": "Культура.РФ",
        "broadcaster_url": event_url,
        "age": age,
        "type": "Мероприятие",
        "address": address,
        "external_id": external_id,
        "warning": "Проверьте источник! Мероприятие может быть отменено",
        "source2": "culture_ulyanovskaya_oblast",
        "source2_url": CULTURE_URL,
    }


def parse_events_culture(html):
    soup = BeautifulSoup(html, "html.parser")
    candidates = find_event_candidates_culture(soup)
    print(f"\n[Culture.ru] Кандидатов найдено: {len(candidates)}")

    events = []
    seen_ids = set()
    for container, event_url in candidates:
        try:
            event = parse_event_culture(container, event_url)
            if not event:
                continue
            ext_id = event["external_id"]
            if ext_id not in seen_ids:
                seen_ids.add(ext_id)
                events.append(event)
        except Exception as error:
            print(f"Ошибка обработки Culture.ru: {error}")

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
    print("ПАРСЕР МЕРОПРИЯТИЙ (STAND UP КЛУБ + QTICKETS + КУЛЬТУРА.РФ)")
    print("=" * 60)

    all_events = []
    seen_batch_ids = set()

    # 1. Stand Up клуб
    try:
        standup_html = get_source_html(STANDUP_URL, "сайт Stand Up клуба")
        standup_events = parse_events_standup(standup_html)
        for ev in standup_events:
            if ev["external_id"] not in seen_batch_ids:
                seen_batch_ids.add(ev["external_id"])
                all_events.append(ev)
    except Exception as error:
        print(f"\nОшибка получения/парсинга Stand Up клуба: {error}")

    # 2. Qtickets Ульяновск
    try:
        qtickets_html = get_source_html(QTICKETS_URL, "сайт Qtickets Ульяновск")
        qtickets_events = parse_events_qtickets(qtickets_html)
        for ev in qtickets_events:
            if ev["external_id"] not in seen_batch_ids:
                seen_batch_ids.add(ev["external_id"])
                all_events.append(ev)
    except Exception as error:
        print(f"\nОшибка получения/парсинга Qtickets: {error}")

    # 3. Культура.РФ — Ульяновская область
    try:
        culture_html = get_source_html(CULTURE_URL, "сайт Культура.РФ (Ульяновская область)")
        culture_events = parse_events_culture(culture_html)
        for ev in culture_events:
            if ev["external_id"] not in seen_batch_ids:
                seen_batch_ids.add(ev["external_id"])
                all_events.append(ev)
    except Exception as error:
        print(f"\nОшибка получения/парсинга Культура.РФ: {error}")

    print(f"\nВсего распознано валидных мероприятий: {len(all_events)}")
    for event in all_events:
        print(
            f"- [{event.get('source')}] "
            f"{event.get('start_date')} | "
            f"{event.get('title')} | "
            f"price={event.get('price')} | "
            f"img={event.get('image_url')} | "
            f"external_id={event.get('external_id')}"
        )

    # 4. Авторизация и сверка с уже существующими в БД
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
                f"НОВОЕ: {event['title']} | "
                f"{event['start_date']} | "
                f"external_id={external_id}"
            )
            new_events.append(event)

    # 5. Добавление только новых мероприятий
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
