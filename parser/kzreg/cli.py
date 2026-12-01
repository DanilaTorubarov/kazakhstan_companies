"""Command line interface."""
import argparse
import json
import os
import pathlib
import sys
from datetime import date, timedelta

from . import afsa, config, export, filters, parse, schema, store
from .client import EgovClient, EgovError


def _force_utf8():
    """Windows consoles default to cp866/cp1251, and neither can encode Kazakh
    letters (ә, ұ, қ, ң, ө, ғ, і). Without this, printing a record blows up with
    UnicodeEncodeError as soon as output is redirected - which is exactly what a
    scheduled task does."""
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


_OPENED = []


def _open_folder(path):
    """Show the result to the user. Done from Python, not from the .bat, because
    a SharePoint path usually contains Cyrillic and would not survive being
    piped through a cp866 console."""
    if _OPENED:
        return          # a catch-up run makes several files; one window is enough
    _OPENED.append(path)
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # noqa: S606 - Windows-only API
        elif sys.platform == "darwin":
            __import__("subprocess").Popen(["open", str(path)])
    except Exception:
        pass


def _say(message=""):
    sys.stderr.write(message + "\n")
    sys.stderr.flush()


def _day(text):
    return date.fromisoformat(text) if text else None


def _resolve_day(client, args):
    """Explicit --day, else the most recent day that actually has registrations."""
    chosen = _day(args.day)
    if chosen:
        return chosen
    start = date.today() - timedelta(days=1)
    _say("Дата не указана — ищу последний рабочий день с регистрациями...")
    found = client.latest_day(
        start, log=lambda d, n: _say("  %s: %d" % (d, n)))
    if not found:
        raise SystemExit("За последний 21 день регистраций не найдено — возможно, база не обновлялась.")
    if found != start:
        _say("Ближайший рабочий день с данными: %s (%s), вместо %s."
             % (found, found.strftime("%A"), start))
    return found


# --------------------------------------------------------------------------- setup

KEY_URL = "https://data.egov.kz/profile/apikeylist"


def _write_key(key):
    path = config.ROOT / ".env"
    lines = []
    if path.exists():
        lines = [ln for ln in path.read_text(encoding="utf-8").splitlines()
                 if not ln.strip().startswith("DATA_EGOV_API_KEY")]
    lines.append("DATA_EGOV_API_KEY=%s" % key)
    path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")


def _key_works(key):
    try:
        EgovClient(key=key).query({"size": 1})
        return True
    except (EgovError, OSError):
        return False


def cmd_setup(args):
    """Interactive first-run setup, aimed at a non-technical user."""
    print()
    print("=" * 58)
    print("  Настройка доступа к базе data.egov.kz")
    print("=" * 58)
    print()

    config.load_dotenv()
    current = os.environ.get("DATA_EGOV_API_KEY", "").strip()

    if current:
        print("Ключ уже сохранён, проверяю...")
        if _key_works(current):
            print("Ключ работает. Настройка не нужна.\n")
            _print_next_steps()
            return
        print("Сохранённый ключ не работает — введём заново.\n")

    print("Нужен бесплатный ключ доступа. Как его получить:")
    print("  1. Откройте  https://data.egov.kz/  и зарегистрируйтесь.")
    print("  2. Зайдите на  %s" % KEY_URL)
    print("  3. Создайте ключ и скопируйте его.")
    print()

    for attempt in range(3):
        try:
            key = input("Вставьте ключ сюда и нажмите Enter: ").strip()
        except EOFError:
            raise SystemExit("\nВвод недоступен. Впишите ключ в файл .env вручную.")
        if not key:
            print("Пусто. Попробуйте ещё раз.\n")
            continue
        print("Проверяю ключ...")
        if _key_works(key):
            _write_key(key)
            print("Готово, ключ сохранён.\n")
            _print_next_steps()
            return
        print("Этот ключ не подошёл (осталось попыток: %d).\n" % (2 - attempt))

    raise SystemExit("Не удалось проверить ключ. Проверьте интернет и повторите установку.")


def _print_next_steps():
    print("Что дальше:")
    if getattr(sys, "frozen", False):
        print("  Сейчас запустится выгрузка, а готовый Excel появится в папке  out")
    else:
        print("  Чтобы собрать таблицу — запустите файл  start.bat")
        print("  Готовый файл Excel появится в папке  out")
    print()


# --------------------------------------------------------------------------- probe

def cmd_probe(args):
    client = EgovClient()
    _say("GET %s" % client.url)
    sample = client.query({"size": 5})
    if not sample:
        raise SystemExit("API вернул пустую страницу.")
    _say("OK — в выборке %d записей.\n" % len(sample))
    print(json.dumps(sample[0], ensure_ascii=False, indent=2))

    mapping = schema.detect(sample[0])
    schema.save(mapping)
    _say("\nОпределена карта полей (сохранена в %s):" % config.FIELD_MAP_PATH)
    for field in list(schema.REQUIRED) + list(schema.OPTIONAL):
        key = mapping.get(field)
        flag = "" if key else ("  <-- ОБЯЗАТЕЛЬНО, заполните вручную"
                               if field in schema.REQUIRED else "  (необязательно, отсутствует)")
        _say("  %-10s -> %s%s" % (field, key or "-", flag))

    missing = schema.check(mapping)
    if missing:
        _say("\nОтсутствуют обязательные поля: %s. Отредактируйте field_map.json."
             % ", ".join(missing))

    address = schema.get(sample[0], mapping, "address")
    _say("\nРазобрано из поля адреса:")
    for key, value in parse.enrich(address).items():
        _say("  %-14s %s" % (key, value or "-"))


# --------------------------------------------------------------------------- fetch

def _prepare(args):
    client = EgovClient()
    mapping = schema.load_or_detect(client.query({"size": 1})[0])
    missing = schema.check(mapping)
    if missing:
        raise SystemExit("Карта полей неполная: %s. Проверьте %s."
                         % (", ".join(missing), config.FIELD_MAP_PATH))
    return client, mapping


def _fetch_day(client, mapping, target):
    _say("Загружаю регистрации за %s ..." % target)
    total = store.write(target, client.iter_day(
        target.isoformat(),
        date_field=mapping["reg_date"],
        log=lambda n: _say("  загружено записей: %d" % n)))
    _say("Сохранено в кэш: %d записей (%s)" % (total, store.path_for(target)))


def cmd_fetch(args):
    client, mapping = _prepare(args)
    target = _resolve_day(client, args)
    if store.path_for(target).exists() and not args.force:
        raise SystemExit("День %s уже скачан (добавьте --force для повторной загрузки)." % target)
    _fetch_day(client, mapping, target)
    return target


def _pending_days(client, mapping, args):
    """Working days in the look-back window that have not been exported yet for this city.

    Checking per-city Excel outputs lets the user switch between cities on the
    same day (reusing cached raw data without extra API calls).
    """
    yesterday = date.today() - timedelta(days=1)
    _say("Ищу рабочие дни, за которые ещё не было выгрузки...")
    days = client.working_days(
        yesterday, args.back, date_field=mapping["reg_date"],
        log=lambda d, n: _say("  %s %s: %s" % (
            d, d.strftime("%a"), n if n else "выходной / нет данных")))

    scope = "kz" if getattr(args, "all_cities", False) else args.city
    out_dir = config.out_dir()
    exported_for_scope = {
        d for d in days
        if (out_dir / ("companies-%s-%s.xlsx" % (scope, d.isoformat()))).exists()
    }
    has_any_export = out_dir.exists() and any(out_dir.glob("companies-%s-*.xlsx" % scope))
    pending = [d for d in days if d not in exported_for_scope]
    if not has_any_export and pending:
        # First ever run for this city: just the newest day, not a week of backlog.
        pending = pending[-1:]
    return pending


# --------------------------------------------------------------------------- recheck

def _recheck(client, mapping, back, city, all_cities, out=None, only_phones=False, use_afsa=True):
    """Re-fetch recently cached days and report what the register added later.

    Measured on four days over two weeks: not one company without a phone ever
    gained one, but 21 companies were inserted into past days after the fact
    (5 of them with a phone). So the value here is catching late arrivals, not
    watching existing rows for contacts.
    """
    days = [d for d in store.available() if d >= date.today() - timedelta(days=back)]
    if not days:
        _say("Нечего перепроверять - нет сохранённых дней.")
        return []

    _say("Перепроверяю %d дн. (окно %d дн.)..." % (len(days), back))
    found = []
    watched = 0      # companies that had no phone when we last saw them
    gained_total = 0
    for day in days:
        old = {schema.get(r, mapping, "bin"): r for r in store.read(day)}
        watched += sum(
            1 for r in old.values()
            if not parse.phones(schema.get(r, mapping, "address"))
            and (all_cities or filters.in_city(r, mapping, city)))
        fresh = client.fetch_day(day.isoformat(), date_field=mapping["reg_date"])
        appeared, gained = [], []
        for bin_, record in fresh.items():
            if bin_ not in old:
                appeared.append(record)
            elif (not parse.phones(schema.get(old[bin_], mapping, "address"))
                  and parse.phones(schema.get(record, mapping, "address"))):
                gained.append(record)
        if appeared or gained:
            merged = dict(old)          # never drop a row the API stopped returning
            merged.update(fresh)
            store.write(day, iter(merged.values()))
        for record in appeared:
            found.append((record, "новая, добавлена позже (%s)" % day))
        for record in gained:
            found.append((record, "ПОЯВИЛСЯ ТЕЛЕФОН (был зарегистрирован %s)" % day))
        gained_total += len(gained)
        if appeared or gained:
            _say("  %s: добавлено %d, появился телефон у %d"
                 % (day, len(appeared), len(gained)))

    # Always report the contact check, even (especially) when it finds nothing:
    # a silent check looks like no check at all.
    _say("Проверка контактов: под наблюдением %d компаний без телефона, "
         "новых телефонов найдено %d." % (watched, gained_total))
    store.append_phone_check(back, len(days), watched, gained_total)

    today = date.today().isoformat()
    store.append_additions([{"found_on": today, "note": note, "record": record}
                            for record, note in found])

    # Everything found today, including earlier runs today - recheck folds its
    # results into the cache, so a re-run would not rediscover them.
    entries = store.read_additions(found_on=today)
    by_bin = {}
    for entry in entries:
        by_bin[entry["record"].get("bin")] = entry
    pool = [(e["record"], e["note"]) for e in by_bin.values()]
    if only_phones:
        pool = [(r, n) for r, n in pool if n.startswith("ПОЯВИЛСЯ")]

    total_kz = len(pool)
    if not all_cities:
        pool = [(r, n) for r, n in pool if filters.in_city(r, mapping, city)]
    if not pool:
        if only_phones:
            _say("Файл не создан: ни у одной компании телефон не появился.")
        elif total_kz:
            _say("Дополнений по %s нет (по РК за эти дни добавлено %d)."
                 % (city, total_kz))
        else:
            _say("Изменений нет - реестр за проверенные дни не пополнялся.")
        return []

    records = sorted((r for r, _ in pool), key=lambda r: schema.get(r, mapping, "name"))
    notes = {schema.get(r, mapping, "bin"): n for r, n in pool}
    with_phone = sum(1 for r in records if parse.phones(schema.get(r, mapping, "address")))
    emails = afsa.enrich_emails(records, mapping, log=_say) if use_afsa else {}
    _say("Найдено дополнений: %d, из них с телефоном %d, с email (МФЦА) %d."
         % (len(records), with_phone, len(emails)))

    config.ensure_dirs()
    prefix = "phones-found" if only_phones else "additions"
    path = out or (config.out_dir() / ("%s-%s-%s.xlsx" % (
        prefix, "kz" if all_cities else city, date.today().isoformat())))
    export.write(records, mapping, path,
                 sheet_title="Новые телефоны" if only_phones else "Дополнения",
                 notes=notes,
                 emails=emails)
    _say("Сохранено: %s" % path)
    return records


def cmd_phones(args):
    """Contact re-check on its own: only companies that gained a phone."""
    client, mapping = _prepare(args)
    _recheck(client, mapping, args.back, args.city, args.all_cities, args.out,
             only_phones=True, use_afsa=not getattr(args, "no_afsa", False))
    _say("Журнал проверок: %s" % store.PHONE_LOG_PATH)
    if getattr(args, "open", False):
        _open_folder(config.out_dir())


def cmd_recheck(args):
    client, mapping = _prepare(args)
    _recheck(client, mapping, args.back, args.city, args.all_cities, args.out,
             use_afsa=not getattr(args, "no_afsa", False))
    if getattr(args, "open", False):
        _open_folder(config.out_dir())


# --------------------------------------------------------------------------- report

def cmd_report(args):
    target = _day(args.day)
    if target is None:
        days = store.available()
        if not days:
            raise SystemExit("Пока нет скачанных данных — сначала запустите выгрузку.")
        target = days[-1]
    if not store.path_for(target).exists():
        raise SystemExit("Данные за %s не найдены в кэше — запустите fetch --day %s." % (target, target))

    mapping = schema.load_or_detect()
    records = list(store.read(target))
    if not args.all_cities:
        records = [r for r in records if filters.in_city(r, mapping, args.city)]
    records.sort(key=lambda r: schema.get(r, mapping, "name"))

    with_phone = sum(1 for r in records
                     if parse.phones(schema.get(r, mapping, "address")))
    emails = {}
    if not getattr(args, "no_afsa", False):
        emails = afsa.enrich_emails(records, mapping, log=_say)
    with_email = sum(1 for r in records if emails.get(schema.get(r, mapping, "bin")))

    scope = "по всему РК" if args.all_cities else args.city
    _say("%s, %s: %d компаний, с телефоном %d (%.0f%%), с email (МФЦА) %d."
         % (target, scope, len(records), with_phone,
            100.0 * with_phone / len(records) if records else 0, with_email))

    config.ensure_dirs()
    out = args.out or (config.out_dir() / ("companies-%s-%s.xlsx" % (
        "kz" if args.all_cities else args.city, target.isoformat())))
    export.write(records, mapping, out,
                 sheet_title="Зарег. %s" % target.strftime("%d.%m.%Y"),
                 emails=emails)
    _say("Сохранено: %s" % out)

    if getattr(args, "open", False):
        _open_folder(out.parent)


def _backfill_afsa_emails(mapping, back, city, all_cities, skip_days=None):
    """Retry missing AFSA emails for recent cached days and refresh their Excel files."""
    skip = set(skip_days or ())
    days = [d for d in store.available()
            if d >= date.today() - timedelta(days=back) and d not in skip]
    if not days:
        return

    cache = afsa.load_cache()
    for day in days:
        records = list(store.read(day))
        if not all_cities:
            records = [r for r in records if filters.in_city(r, mapping, city)]
        if not records:
            continue
        records.sort(key=lambda r: schema.get(r, mapping, "name"))

        missing_bins = [
            schema.get(r, mapping, "bin")
            for r in records
            if afsa.is_aifc(r, mapping) and not cache.get(schema.get(r, mapping, "bin"), "")
        ]
        if not missing_bins:
            continue

        emails = afsa.enrich_emails(records, mapping, log=_say)
        newly_resolved = [b for b in missing_bins if emails.get(b)]
        if not newly_resolved:
            continue

        cache.update({b: emails[b] for b in newly_resolved})
        out = config.out_dir() / ("companies-%s-%s.xlsx" % (
            "kz" if all_cities else city, day.isoformat()))
        try:
            export.write(records, mapping, out,
                         sheet_title="Зарег. %s" % day.strftime("%d.%m.%Y"),
                         emails=emails)
            _say("Обновлён файл за %s (добавлены email МФЦА): %s" % (day, out))
        except PermissionError:
            _say("Не удалось обновить %s — файл открыт в Excel, закройте его и запустите программу ещё раз." % out)


def cmd_run(args):
    client, mapping = _prepare(args)

    if args.day:
        targets = [_day(args.day)]
    else:
        targets = _pending_days(client, mapping, args)
        if not targets:
            _say("Новых рабочих дней нет - всё доступное уже выгружено.")

    requested_out = args.out
    for target in targets:
        # Re-running on the same day must not be an error: start.bat and the
        # scheduler both hit this whenever the register has not moved on yet.
        if store.path_for(target).exists() and not args.force:
            _say("День %s уже скачан, беру сохранённые данные." % target)
        else:
            _fetch_day(client, mapping, target)
        args.day = target.isoformat()
        args.out = requested_out if len(targets) == 1 else None
        _say()
        cmd_report(args)
        _say()

    if args.recheck:
        _recheck(client, mapping, args.recheck, args.city, args.all_cities,
                 use_afsa=not getattr(args, "no_afsa", False))

    if not getattr(args, "no_afsa", False):
        _backfill_afsa_emails(mapping, args.back, args.city, args.all_cities,
                              skip_days=set(targets))

    if getattr(args, "open", False):
        _open_folder(config.out_dir())


def cmd_afsa(args):
    """Fetch Private Companies (ЧК) / AIFC entities directly from publicreg.myafsa.com."""
    target = _day(args.day)
    only_private = not getattr(args, "all_forms", False)
    records, emails = afsa.fetch_recent(
        days_back=args.back,
        target_day=target,
        only_private=only_private,
        log=_say,
    )
    if not records:
        _say("За выбранный период новых компаний в МФЦА не найдено.")
        return

    with_email = sum(1 for r in records if emails.get(r.get("bin", "")))
    _say("МФЦА: найдено %d компаний, из них с email %d." % (len(records), with_email))

    config.ensure_dirs()
    stamp = target.isoformat() if target else date.today().isoformat()
    prefix = "afsa-private" if only_private else "afsa-all"
    out = args.out or (config.out_dir() / ("%s-%s.xlsx" % (prefix, stamp)))
    title = "МФЦА %s" % target.strftime("%d.%m.%Y") if target else "МФЦА за %d дн." % args.back
    export.write(records, afsa.STATIC_MAPPING, out, sheet_title=title, emails=emails)
    _say("Сохранено: %s" % out)

    if getattr(args, "open", False):
        _open_folder(out.parent)


def cmd_days(args):
    client = EgovClient()
    mapping = schema.load_or_detect()
    start = _day(args.day) or date.today()
    _say("Регистрации по дням (лимит ответа сервера — 100):")
    for offset in range(args.back):
        current = start - timedelta(days=offset)
        found = client.count_day(current.isoformat(), mapping["reg_date"])
        print("  %s %s  %s%s" % (current, current.strftime("%a"), found,
                                 "+" if found == 100 else ""))


def cmd_cached(args):
    days = store.available()
    if not days:
        _say("Кэш пока пуст.")
        return
    for day in days:
        size = store.path_for(day).stat().st_size / 1024.0
        count = sum(1 for _ in store.read(day))
        print("%s  %5d записей  %6.1f КБ" % (day, count, size))


# --------------------------------------------------------------------------- main

def build_parser():
    parser = argparse.ArgumentParser(
        prog="kzreg",
        description="Выгрузка новых компаний Казахстана из data.egov.kz (gbd_ul) и МФЦА (publicreg.myafsa.com).")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_day(p):
        p.add_argument("--day", help="дата регистрации YYYY-MM-DD "
                                     "(по умолчанию: последний рабочий день с данными)")

    sub.add_parser("setup", help="интерактивная настройка ключа data.egov.kz"
                   ).set_defaults(func=cmd_setup)

    sub.add_parser("probe", help="проверить API-ключ и определить поля"
                   ).set_defaults(func=cmd_probe)

    p = sub.add_parser("fetch", help="скачать регистрации за один день")
    add_day(p)
    p.add_argument("--force", action="store_true", help="перекачать уже сохранённый день")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("report", help="собрать Excel из кэша")
    add_day(p)
    p.add_argument("--city", default="astana", choices=sorted(filters.CITIES))
    p.add_argument("--all-cities", action="store_true", help="не фильтровать по городу")
    p.add_argument("--no-afsa", action="store_true", help="не подтягивать email из МФЦА")
    p.add_argument("--open", action="store_true", help="открыть папку с результатом")
    p.add_argument("-o", "--out", type=pathlib.Path)
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("run", help="скачать новые дни и собрать Excel")
    add_day(p)
    p.add_argument("--city", default="astana", choices=sorted(filters.CITIES))
    p.add_argument("--all-cities", action="store_true")
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-afsa", action="store_true", help="не подтягивать email из МФЦА")
    p.add_argument("--back", type=int, default=7,
                   help="сколько дней назад искать невыгруженные рабочие дни (7)")
    p.add_argument("--recheck", type=int, default=14, metavar="N",
                   help="перепроверить последние N дней на дозаполнение реестра "
                        "(0 - выключить)")
    p.add_argument("--open", action="store_true",
                   help="открыть папку с готовыми файлами")
    p.add_argument("-o", "--out", type=pathlib.Path)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("recheck",
                       help="перепроверить прошлые дни: что реестр добавил задним числом")
    p.add_argument("--back", type=int, default=14,
                   help="сколько последних сохранённых дней перепроверить (14)")
    p.add_argument("--city", default="astana", choices=sorted(filters.CITIES))
    p.add_argument("--all-cities", action="store_true")
    p.add_argument("--no-afsa", action="store_true", help="не подтягивать email из МФЦА")
    p.add_argument("--open", action="store_true")
    p.add_argument("-o", "--out", type=pathlib.Path)
    p.set_defaults(func=cmd_recheck)

    p = sub.add_parser("phones",
                       help="проверить компании прошлых дней на появление телефона")
    p.add_argument("--back", type=int, default=30,
                   help="сколько последних дней проверять (30)")
    p.add_argument("--city", default="astana", choices=sorted(filters.CITIES))
    p.add_argument("--all-cities", action="store_true")
    p.add_argument("--no-afsa", action="store_true", help="не подтягивать email из МФЦА")
    p.add_argument("--open", action="store_true")
    p.add_argument("-o", "--out", type=pathlib.Path)
    p.set_defaults(func=cmd_phones)

    p = sub.add_parser("afsa",
                       help="выгрузить ЧК / компании МФЦА с publicreg.myafsa.com (включая email)")
    add_day(p)
    p.add_argument("--back", type=int, default=3,
                   help="за сколько последних дней выгружать (3)")
    p.add_argument("--all-forms", action="store_true",
                   help="включать все формы МФЦА, а не только Private Company (ЧК)")
    p.add_argument("--open", action="store_true",
                   help="открыть папку с готовыми файлами")
    p.add_argument("-o", "--out", type=pathlib.Path)
    p.set_defaults(func=cmd_afsa)

    p = sub.add_parser("days", help="показать количество регистраций по дням")
    p.add_argument("--day", help="начиная с этой даты (по умолчанию: сегодня)")
    p.add_argument("--back", type=int, default=14)
    p.set_defaults(func=cmd_days)

    sub.add_parser("cached", help="показать список кэшированных дней").set_defaults(func=cmd_cached)
    return parser


_CITY_MENU = {
    "": ["--city", "astana"],
    "1": ["--city", "astana"],
    "2": ["--city", "almaty"],
    "3": ["--city", "karaganda"],
    "4": ["--city", "shymkent"],
    "5": ["--all-cities"],
}


def _choose_city():
    """Ask which city to export when launched interactively without CLI flags."""
    print()
    print("=" * 58)
    print("  Выберите город для выгрузки новых компаний:")
    print("=" * 58)
    print("  1. Астана (по умолчанию)")
    print("  2. Алматы")
    print("  3. Караганда")
    print("  4. Шымкент")
    print("  5. Весь Казахстан")
    print()

    while True:
        try:
            choice = input("Введите номер (1-5) и нажмите Enter [1]: ").strip()
        except EOFError:
            return ["--city", "astana"]
        if choice in _CITY_MENU:
            print()
            return list(_CITY_MENU[choice])
        print("Неверный выбор. Введите цифру от 1 до 5 (или просто Enter для Астаны).")


def _interactive_default():
    """Zero-config flow when launched without arguments (e.g. double-clicking kzreg.exe)."""
    config.load_dotenv()
    if not os.environ.get("DATA_EGOV_API_KEY", "").strip():
        cmd_setup(argparse.Namespace())
    city_flags = _choose_city()
    args = build_parser().parse_args(["run", "--open"] + city_flags)
    args.func(args)


def main(argv=None):
    _force_utf8()
    raw_argv = sys.argv[1:] if argv is None else argv
    frozen = getattr(sys, "frozen", False)

    try:
        if not raw_argv:
            _interactive_default()
            return 0
        args = build_parser().parse_args(raw_argv)
        args.func(args)
        return 0
    except EgovError as exc:
        _say("Ошибка API data.egov.kz: %s" % exc)
        return 1
    except SystemExit as exc:
        if exc.code not in (0, None):
            _say(str(exc.code))
            return 1
        return 0
    except KeyboardInterrupt:
        _say("\nОперация прервана пользователем.")
        return 130
    except Exception as exc:
        _say("Неожиданная ошибка: %s" % exc)
        return 1
    finally:
        if frozen and not raw_argv:
            try:
                input("\nНажмите Enter, чтобы закрыть окно...")
            except EOFError:
                pass
