"""Excel output."""
from typing import Dict, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import parse, schema

# (header, source, width). `source` is either a schema field or a parsed key.
COLUMNS = [
    ("Наименование", ("field", "name"), 55),
    ("БИН", ("field", "bin"), 15),
    ("Дата регистрации", ("field", "reg_date"), 16),
    ("Телефон", ("parsed", "phone"), 17),
    ("Доп. телефоны", ("parsed", "phone_extra"), 20),
    ("Адрес", ("parsed", "address_clean"), 55),
    ("Район", ("parsed", "district"), 18),
    ("Индекс", ("parsed", "postal"), 10),
    ("Вид деятельности (ОКЭД)", ("field", "oked"), 38),
    ("Руководитель", ("field", "director"), 30),
    ("Статус", ("field", "status"), 16),
    ("E-mail", ("email", None), 28),
    ("Комментарий", ("blank", None), 24),
]

HEADER_FILL = PatternFill("solid", fgColor="1F3864")
HEADER_FONT = Font(color="FFFFFF", bold=True)
WRAP_HEADERS = {"Наименование", "Адрес", "Вид деятельности (ОКЭД)"}
TEXT_HEADERS = {"БИН", "Телефон", "Доп. телефоны", "Индекс"}


def write(records, mapping, path, sheet_title="Новые компании", notes=None, emails=None):
    # type: (List[Dict], Dict, object, str, Dict, Dict) -> int
    """`notes` maps BIN -> short explanation; when given, an extra leading
    column says why each row is in the file."""
    columns = list(COLUMNS)
    if notes is not None:
        columns.insert(0, ("Что изменилось", ("note", None), 26))

    book = Workbook()
    sheet = book.active
    sheet.title = sheet_title[:31]

    for index, (title, _source, width) in enumerate(columns, start=1):
        cell = sheet.cell(row=1, column=index, value=title)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.row_dimensions[1].height = 30

    for row, record in enumerate(records, start=2):
        extra = parse.enrich(schema.get(record, mapping, "address"))
        for index, (title, (kind, key), _width) in enumerate(columns, start=1):
            if kind == "note":
                value = (notes or {}).get(schema.get(record, mapping, "bin"), "")
            elif kind == "field":
                value = schema.get(record, mapping, key)
                if key == "reg_date":
                    value = value[:10]  # some rows carry a "+05:00" tail
            elif kind == "parsed":
                value = extra.get(key, "")
            elif kind == "email":
                value = (emails or {}).get(schema.get(record, mapping, "bin"), "")
            else:
                value = ""
            cell = sheet.cell(row=row, column=index, value=value)
            cell.alignment = Alignment(vertical="top", wrap_text=title in WRAP_HEADERS)
            if title in TEXT_HEADERS:
                cell.number_format = "@"  # no scientific notation, keep leading zeros

    sheet.freeze_panes = "A2"
    if records:
        sheet.auto_filter.ref = "A1:%s%d" % (get_column_letter(len(columns)), len(records) + 1)

    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    return len(records)
