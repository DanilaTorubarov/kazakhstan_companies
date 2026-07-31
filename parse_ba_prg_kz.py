"""
Парсер списка компаний с ba.prg.kz/list -> Excel.

Логика разбора карточки в списке (page=N&pageSize=M):
  <section class="list">
    <div class="card">                  <- карточка компании
        <a href="/kato/BIN-slug/">Название компании</a>
        <div class="flex">
            <span class="gray">БИН ...номер...</span>
        </div>
        <div class="reliability">
            <span>85</span>              <- цифра благонадёжности
        </div>
        <span class="gray">Дата основания</span>
        <span class="item">01.01.2010</span>
        <span class="gray">Адрес</span>
        <span class="item">г. Алматы, ...</span>
        ... (ещё пары gray/item) ...
    </div>
    ... другие карточки ...
  </section>

Поиск класса "gray"/"item" сделан без привязки к конкретному тегу
(span или div) — на случай если разметка отличается местами.

Телефон в списке НЕ выводится, поэтому для колонки "Телефоны" скрипт
дополнительно заходит на страницу каждой компании (ссылка берётся из <a>
в карточке) и вытаскивает все <a href="tel:...">.
Это заметно увеличивает число запросов (1 доп. запрос на каждую компанию),
поэтому есть флаг FETCH_PHONES, чтобы это можно было отключить.
"""

import re
import sys
import time
import requests
from bs4 import BeautifulSoup
import openpyxl
from openpyxl.utils import get_column_letter

BASE_URL = "https://ba.prg.kz"
LIST_URL = f"{BASE_URL}/list"
OUTPUT_XLSX = "companies.xlsx"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
}

MAX_PAGES = 6700          # предохранитель от бесконечного цикла
REQUEST_DELAY = 0.3      # пауза между запросами списка
DETAIL_DELAY = 0.3       # пауза между запросами детальных страниц (за телефонами)
PAGE_SIZE = 50            # компаний на странице
FETCH_PHONES = True       # ходить ли на страницу каждой компании за телефоном


def get_page_url(page: int) -> str:
    """Формирует URL страницы списка."""
    return f"{LIST_URL}?page={page}&pageSize={PAGE_SIZE}"


def clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def find_class(container, class_name):
    """Ищет первый тег с данным классом независимо от имени тега (span/div/...)."""
    return container.find(class_=class_name)


def find_all_class(container, class_name):
    return container.find_all(class_=class_name)


def parse_card(card) -> dict:
    """Достаёт из одной карточки: название, ссылку, БИН, благонадёжность, пары gray/item."""
    data = {}

    # Название компании и ссылка на детальную страницу — первый <a> в карточке
    a_tag = card.find("a")
    data["Название"] = clean_text(a_tag.get_text()) if a_tag else ""
    detail_url = ""
    if a_tag and a_tag.get("href"):
        href = a_tag["href"]
        detail_url = href if href.startswith("http") else BASE_URL + href
    data["_detail_url"] = detail_url  # служебное поле, в итоговую таблицу не идёт как есть

    # БИН — класс "gray" внутри первого div.flex
    flex_div = card.find("div", class_="flex")
    if flex_div:
        bin_tag = find_class(flex_div, "gray")
        if bin_tag:
            bin_text = clean_text(bin_tag.get_text())
            digits = re.search(r"\d{10,15}", bin_text)
            data["БИН"] = digits.group(0) if digits else bin_text

    # # Благонадёжность — цифра внутри div.reliability
    # rel_div = card.find("div", class_="reliability")
    # if rel_div:
    #     rel_span = rel_div.find("span")
    #     if rel_span:
    #         data["Благонадёжность"] = clean_text(rel_span.get_text())

    # Остальные характеристики: пары class="gray" (лейбл) + следующий class="item" (значение)
    gray_tags = find_all_class(card, "gray")
    for gray in gray_tags:
        if flex_div and gray.parent == flex_div:
            continue  # это БИН, уже обработан
        label = clean_text(gray.get_text())
        item = gray.find_next_sibling(class_="item")
        value = clean_text(item.get_text()) if item else ""
        if label:
            data[label] = value

    return data


def fetch_page(page: int):
    url = get_page_url(page)
    resp = requests.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    section = soup.find("section", class_="list")
    if not section:
        return []

    cards = section.find_all("div", class_="card")
    return cards


def fetch_phones(detail_url: str) -> str:
    """Заходит на страницу компании и собирает все номера из <a href="tel:...">."""
    if not detail_url:
        return ""
    try:
        resp = requests.get(detail_url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"  Не удалось получить телефон ({detail_url}): {e}")
        return ""

    soup = BeautifulSoup(resp.text, "html.parser")
    tel_links = soup.find_all("a", href=re.compile(r"^tel:"))
    phones = []
    for tel in tel_links:
        num = tel["href"].replace("tel:", "").strip()
        text = clean_text(tel.get_text())
        value = text if text else num
        if value and value not in phones:
            phones.append(value)
    return "; ".join(phones)


def parse_cli_args():
    """
    Разбирает аргументы вида key=value, переданные при запуске скрипта:
        python parse_ba_prg_kz.py pages=1
        python parse_ba_prg_kz.py pages=2 pagesize=20 phones=false output=test.xlsx

    Поддерживаемые ключи:
        pages     -> сколько страниц списка обработать (по умолчанию MAX_PAGES)
        pagesize  -> сколько компаний на страницу (по умолчанию PAGE_SIZE)
        phones    -> true/false — ходить ли за телефонами (по умолчанию FETCH_PHONES)
        output    -> имя xlsx-файла (по умолчанию OUTPUT_XLSX)
    """
    global MAX_PAGES, PAGE_SIZE, FETCH_PHONES, OUTPUT_XLSX

    for arg in sys.argv[1:]:
        if "=" not in arg:
            print(f"Игнорирую непонятный аргумент: {arg}")
            continue
        key, value = arg.split("=", 1)
        key = key.strip().lower()
        value = value.strip()

        if key == "pages":
            MAX_PAGES = int(value)
        elif key == "pagesize":
            PAGE_SIZE = int(value)
        elif key == "phones":
            FETCH_PHONES = value.lower() in ("1", "true", "yes", "on")
        elif key == "output":
            OUTPUT_XLSX = value
        else:
            print(f"Неизвестный аргумент: {key}")


def main():
    parse_cli_args()

    all_rows = []
    columns_order = []

    for page in range(1, MAX_PAGES + 1):
        print(f"Загружаю страницу {page}...")
        try:
            cards = fetch_page(page)
        except requests.RequestException as e:
            print(f"Ошибка запроса на странице {page}: {e}")
            break

        if not cards:
            print("Карточки закончились, останавливаюсь.")
            break

        for card in cards:
            row = parse_card(card)
            if not row.get("Название") and not row.get("БИН"):
                continue

            detail_url = row.pop("_detail_url", "")

            if FETCH_PHONES and detail_url:
                row["Телефоны"] = fetch_phones(detail_url)
                time.sleep(DETAIL_DELAY)

            all_rows.append(row)
            for key in row.keys():
                if key not in columns_order:
                    columns_order.append(key)

        time.sleep(REQUEST_DELAY)

    if not all_rows:
        print("Не удалось найти ни одной компании. Проверьте селекторы.")
        return

    priority = ["Название", "БИН", "Благонадёжность", "Телефоны"]
    ordered_columns = [c for c in priority if c in columns_order] + \
                       [c for c in columns_order if c not in priority]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Компании"

    ws.append(ordered_columns)
    for row in all_rows:
        ws.append([row.get(col, "") for col in ordered_columns])

    for i, col in enumerate(ordered_columns, start=1):
        max_len = max([len(col)] + [len(str(r.get(col, ""))) for r in all_rows])
        ws.column_dimensions[get_column_letter(i)].width = min(max_len + 2, 50)

    wb.save(OUTPUT_XLSX)
    print(f"Готово: {len(all_rows)} компаний сохранено в {OUTPUT_XLSX}")


if __name__ == "__main__":
    main()
