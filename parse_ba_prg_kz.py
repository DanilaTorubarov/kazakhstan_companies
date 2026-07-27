"""
Парсер списка компаний с ba.prg.kz/list -> Excel.

Логика разбора карточки (на основе структуры сайта):
  <section class="list">
    <div ...>                       <- карточка компании
        <a>Название компании</a>
        <div class="flex">
            <span class="gray">БИН ...номер...</span>
        </div>
        <div class="reliability">
            <span>85</span>         <- цифра благонадёжности
        </div>
        <span class="gray">Дата основания</span>
        <span class="item">01.01.2010</span>
        <span class="gray">Адрес</span>
        <span class="item">г. Алматы, ...</span>
        ... (ещё пары gray/item) ...
    </div>
    ... другие карточки ...
  </section>

Пары span.gray / span.item собираются в словарь {характеристика: значение}
и превращаются в отдельные колонки таблицы (у разных карточек могут быть
разные наборы характеристик — скрипт сам объединит все встреченные колонки).

Если список компаний разбит на страницы (пагинация), скрипт последовательно
дёргает ?page=1,2,3... пока на странице не перестанут попадаться карточки.
Если сайт использует другую схему пагинации (например, подгрузку через
отдельный API-запрос), нужно будет поправить функцию get_page_url().
"""

import re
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

MAX_PAGES = 200          # предохранитель от бесконечного цикла
REQUEST_DELAY = 0.5      # пауза между запросами, чтобы не долбить сайт


def get_page_url(page: int) -> str:
    """Формирует URL страницы списка. Поправьте под реальную схему пагинации."""
    if page == 1:
        return LIST_URL
    return f"{LIST_URL}?page={page}"


def clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def parse_card(card) -> dict:
    """Достаёт из одной карточки: название, БИН, благонадёжность и пары gray/item."""
    data = {}

    # Название компании — первый <a> в карточке
    a_tag = card.find("a")
    data["Название"] = clean_text(a_tag.get_text()) if a_tag else ""

    # БИН — span.gray внутри первого div.flex
    flex_div = card.find("div", class_="flex")
    if flex_div:
        bin_span = flex_div.find("span", class_="gray")
        if bin_span:
            bin_text = clean_text(bin_span.get_text())
            # если в спане текст вида "БИН 123456789012" — вытащим только цифры
            digits = re.search(r"\d{10,15}", bin_text)
            data["БИН"] = digits.group(0) if digits else bin_text

    # Благонадёжность — цифра в span внутри div.reliability
    rel_div = card.find("div", class_="reliability")
    if rel_div:
        rel_span = rel_div.find("span")
        if rel_span:
            data["Благонадёжность"] = clean_text(rel_span.get_text())

    # Остальные характеристики: последовательные пары span.gray + span.item
    # (за исключением того gray-спана, что уже использован для БИН)
    gray_spans = card.find_all("span", class_="gray")
    for gray in gray_spans:
        if flex_div and gray.parent == flex_div:
            continue  # это БИН, уже обработан
        label = clean_text(gray.get_text())
        item = gray.find_next_sibling("span", class_="item")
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

    # Карточки — прямые дочерние div секции
    cards = section.find_all("div", recursive=False)
    return cards


def main():
    all_rows = []
    columns_order = []  # чтобы сохранить порядок появления колонок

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
                continue  # пропускаем пустые/служебные div
            all_rows.append(row)
            for key in row.keys():
                if key not in columns_order:
                    columns_order.append(key)

        time.sleep(REQUEST_DELAY)

    if not all_rows:
        print("Не удалось найти ни одной компании. Проверьте селекторы (структура сайта могла отличаться).")
        return

    # Гарантируем, что базовые колонки идут первыми
    priority = ["Название", "БИН", "Благонадёжность"]
    ordered_columns = [c for c in priority if c in columns_order] + \
                       [c for c in columns_order if c not in priority]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Компании"

    ws.append(ordered_columns)
    for row in all_rows:
        ws.append([row.get(col, "") for col in ordered_columns])

    # Автоширина колонок
    for i, col in enumerate(ordered_columns, start=1):
        max_len = max([len(col)] + [len(str(r.get(col, ""))) for r in all_rows])
        ws.column_dimensions[get_column_letter(i)].width = min(max_len + 2, 50)

    wb.save(OUTPUT_XLSX)
    print(f"Готово: {len(all_rows)} компаний сохранено в {OUTPUT_XLSX}")


if __name__ == "__main__":
    main()
