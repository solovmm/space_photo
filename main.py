import sys
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
import requests

# Переменные окружения из GitHub Secrets
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
NASA_API_KEY = os.getenv("NASA_API_KEY", "DEMO_KEY")  # если секрета нет, используем DEMO_KEY

APOD_API_URL = "https://api.nasa.gov/planetary/apod"
APOD_PAGE_BASE = "https://apod.nasa.gov/apod"


def build_apod_page_url(date_str: str | None) -> str:
    """
    Строим персональную ссылку на страницу APOD вида:
    https://apod.nasa.gov/apod/apYYMMDD.html

    Если даты нет или формат странный – падаем обратно на astropix.html.
    """
    if not date_str:
        return f"{APOD_PAGE_BASE}/astropix.html"

    try:
        year, month, day = date_str.split("-")  # "2025-11-26"
        yy = year[2:]                            # "25"
        return f"{APOD_PAGE_BASE}/ap{yy}{month}{day}.html"
    except Exception:
        return f"{APOD_PAGE_BASE}/astropix.html"


def science_apod(today):
    """Use NASA's current APOD feature, not the static social preview."""
    response = requests.get("https://science.nasa.gov/apod/", timeout=(8, 30))
    response.raise_for_status()
    hero = BeautifulSoup(response.content, "html.parser").select_one(".hds-media-detail-hero")
    if not hero:
        raise ValueError("Missing APOD feature")
    date_node = hero.select_one(".media-detail-hero__meta-table td")
    if not date_node or datetime.strptime(date_node.get_text(strip=True), "%B %d, %Y").date() != today:
        raise ValueError("NASA Science has not published today's APOD")
    image = hero.select_one(".media-detail-hero__media img[src]")
    article = hero.select_one(".media-detail-hero__media a[href]")
    link = article["href"] if article else "https://science.nasa.gov/apod/"
    if not link.startswith("https://science.nasa.gov/"):
        link = "https://science.nasa.gov/apod/"
    url = image["src"] if image else None
    if url and not url.startswith(("https://assets.science.nasa.gov/", "https://science.nasa.gov/")):
        raise ValueError("Unexpected image source")
    heading = hero.select_one("h2")
    if not heading or not (url or hero.select_one("video, iframe")):
        raise ValueError("Missing APOD media or heading")
    return dict(title=heading.get_text(" ", strip=True), date=today.isoformat(), link=link,
                media_type="image" if url else "video", image_url=url, hd_image_url=None, raw_url=None)


def get_apod():
    today = datetime.now(ZoneInfo("America/New_York")).date()
    for attempt in range(3):
        try:
            info = api_apod()
            if info["date"] == today.isoformat() and (info["image_url"] or info["raw_url"]):
                return info
        except (requests.RequestException, ValueError, AttributeError) as error:
            print("NASA API unavailable:", type(error).__name__)
        if attempt < 2:
            time.sleep(2 ** (attempt + 1))
    print("Using NASA Science for", today)
    return science_apod(today)


def api_apod():
    """Берем данные APOD с NASA API: заголовок и ссылки на картинку."""
    params = {"api_key": NASA_API_KEY}
    resp = requests.get(APOD_API_URL, params=params, timeout=(8, 25))
    resp.raise_for_status()
    data = resp.json()

    title = data.get("title", "NASA APOD")
    media_type = data.get("media_type", "image")
    date_str = data.get("date")  # "2025-11-26"

    hd_image_url = None
    image_url = None

    if media_type == "image":
        hd_image_url = data.get("hdurl")
        image_url = data.get("url")

    page_url = build_apod_page_url(date_str)

    return {
        "title": title,
        "date": date_str,
        "hd_image_url": hd_image_url,
        "image_url": image_url,
        "media_type": media_type,
        # персональная страница APOD на сайте
        "link": page_url,
        # на всякий случай сохраним сырой url из API (для видео и т.п.)
        "raw_url": data.get("url"),
    }


def build_caption(info):
    """Подпись: название + пустая строка + персональная ссылка на APOD."""
    title = info["title"]
    link = info["link"]

    caption = f"{title}\n\n{link}"
    if len(caption) > 1000:
        caption = caption[:1000]
    return caption


def send_photo(image_url, caption):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto"
    payload = {
        "chat_id": CHAT_ID,
        "photo": image_url,
        "caption": caption,
    }
    r = requests.post(url, data=payload, timeout=30)
    if not r.ok:
        print("Telegram sendPhoto error:", r.status_code, r.text)
    r.raise_for_status()
    return r.json()


def send_message(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": text,
    }
    r = requests.post(url, data=payload, timeout=30)
    if not r.ok:
        print("Telegram sendMessage error:", r.status_code, r.text)
    r.raise_for_status()
    return r.json()


def main():
    if "--dry-run" in sys.argv:
        info = get_apod()
        print(info["date"], build_caption(info))
        if info["image_url"]:
            with requests.get(info["image_url"], stream=True, timeout=30) as resp:
                resp.raise_for_status()
                if not resp.headers.get("Content-Type", "").startswith("image/"):
                    raise ValueError("Invalid APOD image")
        return
    if not TELEGRAM_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    if not CHAT_ID:
        raise RuntimeError("TELEGRAM_CHAT_ID is not set")
    info = get_apod()
    caption = build_caption(info)
    media_type = info.get("media_type", "image")

    # Если это не картинка (например, видео) — шлем текст + raw_url
    if media_type != "image":
        extra = info.get("raw_url") or ""
        text = caption if not extra else f"{caption}\n\n{extra}"
        send_message(text)
        return

    hd_url = info.get("hd_image_url")
    normal_url = info.get("image_url")

    # 1. Пытаемся отправить HD-версию
    if hd_url:
        try:
            send_photo(hd_url, caption)
            return
        except requests.HTTPError:
            print("HD image failed, trying normal URL...")

    # 2. Если HD не получилось или её нет – пробуем обычную картинку
    if normal_url:
        try:
            send_photo(normal_url, caption)
            return
        except requests.HTTPError:
            print("Normal image failed, sending text only...")

    # 3. Совсем без картинок – отправляем просто текст
    send_message(caption)


if __name__ == "__main__":
    main()
