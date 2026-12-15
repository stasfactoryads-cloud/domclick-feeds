#!/usr/bin/env python3
"""Build real estate XML feeds for Domclick, Yandex Realty, Avito and Cian."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

from convert_plans import audit_jpeg, convert_svg, write_report


ROOT = Path(__file__).resolve().parent
FLATS_URL = "https://psk-info.ru/api/flats/?format=json&limit=1000"
PROJECTS_URL = "https://psk-info.ru/api/projects/?format=json"
MARKETING_URL = "https://raw.githubusercontent.com/stasfactoryads-cloud/psk-official-data/main/api/marketing.json"
SITE = "https://psk-info.ru"
CONTACT_PHONE = "+78126403838"
# Nginx replaces this token with the host used for the current XML request.
DEFAULT_PUBLIC_BASE_URL = "http://feed-host.invalid"
MSK = timezone(timedelta(hours=3))
YRL_NS = "http://webmaster.yandex.ru/schemas/feed/realty/2010-06"
ET.register_namespace("", YRL_NS)

# IDs and addresses are taken from the official projects.json catalog.
PROJECTS = [
    {"id": 2, "key": "ladozhsky-avenir", "name": "Ладожский Авенир", "catalog": "Ladozhsky AVENIR", "address": "Санкт-Петербург, пр. Энергетиков, д. 8, корпус 2, стр.1", "metro": "Ладожская", "url": "https://ladoczsky.avenirspb.ru/"},
    {"id": 40, "key": "industrial-avenir", "name": "Индастриал Авенир", "catalog": "Апарт‐отель Industrial AVENIR", "address": "г.Санкт-Петербург, пр. Стачек, 62, литера А", "metro": "Кировский завод", "url": "https://industrialavenir.ru/"},
    {"id": 32, "key": "plus-pulkovsky", "name": "Плюс Пулковский", "catalog": "ПЛЮС Пулковский, сити-квартал", "address": "г.Санкт-Петербург, Пулковское шоссе, участок 24", "metro": "Московская", "url": "https://psk-info.ru/projects/plus-pulkovskij"},
    {"id": 39, "key": "respect", "name": "Респект", "catalog": "«РЕСПЕКТ», жилой квартал", "address": "г. Санкт-Петербург, Полюстровский проспект, 87", "metro": "Лесная", "url": "https://psk-info.ru/projects/zhk-respect"},
    {"id": 44, "key": "akvatoriya", "name": "Акватория", "catalog": "«Акватория», премиальный дом", "address": "г.Санкт-Петербург, Выборгская набережная, дом 61", "metro": "Петроградская", "url": "https://akvatoriya.psk-info.ru/"},
    {"id": 41, "key": "assambleya", "name": "Ассамблея", "catalog": "«Ассамблея», клубный квартал", "address": "г.Санкт-Петербург, Малый проспект Васильевского острова, д. 60", "metro": "Горный институт", "url": "https://assambleya.psk-info.ru/"},
    {"id": 42, "key": "galernaya-gavan", "name": "Галерная Гавань", "catalog": "«Галерная гавань», жилой комплекс", "address": "г.Санкт-Петербург, Васильевский остров, ул. Шкиперский проток, 16-18", "metro": "Приморская", "url": "https://gavan.psk-info.ru/"},
    {"id": 45, "key": "optimist", "name": "Оптимист", "catalog": "Оптимист", "address": "ул. Фучика, 21", "metro": "Бухарестская", "url": "https://optimist.psk-info.ru/"},
    {"id": 43, "key": "sezony", "name": "Сезоны", "catalog": "«Сезоны», видовой комплекс", "address": "г.Санкт-Петербург, Суздальское шоссе, уч.26", "metro": "Проспект Просвещения", "url": "https://sezony.psk-info.ru/"},
    {"id": 30, "key": "bakunina-33", "name": "BAKUNINA 33", "catalog": "BAKUNINA 33, клубный дом", "address": "Санкт-Петербург, проспект Бакунина, д. 33, лит. А", "metro": "Площадь Александра Невского", "url": "https://psk-info.ru/projects/bakunina33"},
    {"id": 22, "key": "severnaya-korona", "name": "Северная корона", "catalog": "«Северная корона», квартиры-резиденции", "address": "Санкт-Петербург, набережная реки Карповки, д. 31, лит. А", "metro": "Петроградская", "url": "https://psk-info.ru/projects/korona"},
]

# Шаблоны вычитаны по description, usps и advantages проекта в marketing.json.
# Параграфы разделяют описание проекта и локацию с инфраструктурой.
PROJECT_DESCRIPTIONS = {
    2: (
        "Сервисный апарт-отель AVENIR бизнес-класса, четвертый проект сети. Мультиформатный комплекс объединяет апартаменты, офисы и коммерческие помещения.",
        "В Красногвардейском районе, примерно в 10 минутах на метро от Невского проспекта. Для резидентов предусмотрены дизайнерское лобби с ресепшен, рабочие зоны и переговорная.",
    ),
    40: (
        "Industrial AVENIR, пятый апарт-отель сети AVENIR, сочетает индустриальную эстетику и сервисный формат. В проекте 739 апартаментов, включая евроформаты и варианты с террасами.",
        "На проспекте Стачек, примерно в 300 метрах от метро «Кировский завод». Предусмотрены коворкинг, офисные и коммерческие помещения, подземный паркинг и лобби с зонами для гостей.",
    ),
    32: (
        "ПЛЮС Пулковский - пятиэтажный сити-квартал из 30 домов. Невысокая застройка, квартиры с патио и центральный зеленый бульвар формируют камерную среду квартала.",
        "В Московском районе, у Пулковского и Волхонского шоссе. В проекте предусмотрены школа со стадионом, два детских сада с бассейнами, игровые пространства и наземные и подземные паркинги.",
    ),
    39: (
        "«РЕСПЕКТ» - жилой квартал комфорт-класса с домами высотой от 7 до 13 этажей. Доступны квартиры с чистовой отделкой и white box.",
        "На Полюстровском проспекте, около 10 минут пешком до метро «Лесная». На территории строятся школа на 1125 учеников и детский сад на 240 мест; предусмотрены закрытая территория, дворы без машин и подземные паркинги.",
    ),
    44: (
        "Премиальный дом «Акватория» объединяет клубный формат, выразительную архитектуру и виды на Большую Невку. В проекте есть евроформаты и квартиры с террасами.",
        "На Выборгской набережной, у Кантемировского моста. Рядом набережные, Лопухинский и Ботанический сады, парки Елагина и Каменного островов.",
    ),
    41: (
        "«Ассамблея» - клубный квартал из пяти домов в исторической части Васильевского острова. Приватное внутреннее пространство дополняют гранд-лобби и инфраструктура для резидентов.",
        "На пересечении Малого проспекта и 24-й линии. В квартале предусмотрены комьюнити-клуб с коворкингом и переговорной, детский клуб, фитнес-зал, бьюти-кабинет, кинозал и библиотека.",
    ),
    42: (
        "«Галерная гавань» - жилой комплекс бизнес-класса у исторического рукотворного залива. По данным проекта, около 80% квартир имеют виды на воду.",
        "На Васильевском острове, рядом с Галерной гаванью, Финским заливом и Большой Невой. Проект предусматривает общественное пространство у набережной и сохраняет связь с историей этой части Петербурга.",
    ),
    45: (
        "«Оптимист» - жилой комплекс бизнес-класса с авторской архитектурой, системой умного дома и планировками концепции «Разумные метры».",
        "До метро «Бухарестская» около 10 минут пешком. В проекте предусмотрены подземный паркинг на 256 машино-мест и современные общественные пространства.",
    ),
    43: (
        "«Сезоны» - видовой жилой комплекс у особо охраняемой природной территории. В проекте предусмотрены квартиры с террасами и патио.",
        "Комплекс расположен у Новоорловского заказника в Приморском районе. Для жителей предусмотрены виды на зеленую территорию и два паркинга с лифтами на 288 машино-мест.",
    ),
    30: (
        "BAKUNINA 33 - клубный дом в историческом центре Петербурга с камерным количеством квартир и выразительной архитектурой.",
        "На проспекте Бакунина, рядом с Невским проспектом и площадью Александра Невского. В пешей доступности набережные, магазины и городская инфраструктура.",
    ),
    22: (
        "«Северная корона» - дом-резиденция у реки Карповки с приватным форматом и квартирами для жизни в Петроградском районе.",
        "На набережной реки Карповки, около 7 минут пешком до метро «Петроградская». Рядом набережная, сады, кафе и культурная инфраструктура района.",
    ),
}

EXCLUDED_PROJECT_PHOTOS = {
    "optimist": {
        "https://storage.yandexcloud.net/psk-media/media/p/gi/i/6b492f77b6cff3de2dd7578f7ff5a2590d1061b1.jpg",
        "https://storage.yandexcloud.net/psk-media/media/p/gi/i/771cfa9ae0be0b2eb1eb20294dc57d650adeff0f.jpg",
    },
}
EXCLUDED_IMAGE_URLS = frozenset().union(*EXCLUDED_PROJECT_PHOTOS.values())


def fetch_json(url: str):
    """Fetch JSON and transparently follow the official API pagination."""
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "PSK-Feed-Generator/1.0"})
    with urllib.request.urlopen(req, timeout=45) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list) or not payload.get("next"):
        return payload
    rows = list(payload["results"])
    next_url = payload.get("next")
    while next_url:
        # The API currently returns an http:// pagination link even when the
        # first request was HTTPS. Keep the feed worker on HTTPS.
        if next_url.startswith("http://psk-info.ru/"):
            next_url = "https://" + next_url[len("http://"):]
        req = urllib.request.Request(next_url, headers={"Accept": "application/json", "User-Agent": "PSK-Feed-Generator/1.0"})
        with urllib.request.urlopen(req, timeout=45) as response:
            page = json.loads(response.read().decode("utf-8"))
        rows.extend(page.get("results", []))
        next_url = page.get("next")
    return {"count": len(rows), "results": rows}


def clean(value) -> str:
    if value is None:
        return ""
    value = str(value).replace("ё", "е").replace("Ё", "Е").replace("—", "–")
    return re.sub(r"\s+", " ", value).strip()


def add(parent, tag, value=None, **attrs):
    if value is None and not attrs:
        return None
    el = ET.SubElement(parent, tag, {k.replace("_", "-"): str(v) for k, v in attrs.items() if v is not None})
    if value is not None:
        el.text = clean(value)
    return el


def add_yrl(parent, element_name, value=None, **attrs):
    if value is None and not attrs:
        return None
    el = ET.SubElement(parent, f"{{{YRL_NS}}}{element_name}", {k.replace("_", "-"): str(v) for k, v in attrs.items() if v is not None})
    if value is not None:
        el.text = clean(value)
    return el


def valid_flats(payload):
    rows = payload.get("flats", payload.get("results", [])) if isinstance(payload, dict) else payload
    return [f for f in rows if isinstance(f, dict)]


def project_catalog(projects_payload):
    rows = projects_payload if isinstance(projects_payload, list) else projects_payload.get("projects", projects_payload.get("results", []))
    return {(p.get("psk_info_id") if p.get("psk_info_id") is not None else p.get("id")): p for p in rows if p.get("psk_info_id") is not None or p.get("id") is not None}


def is_free(flat):
    return clean(flat.get("status")).lower() in {"свободно", "available", "free"}


def is_booked(flat):
    return clean(flat.get("status")).lower() in {"бронь", "забронировано", "booked", "reserved"}


def price_of(flat):
    try:
        return int(float(flat.get("price") or 0))
    except (TypeError, ValueError):
        return 0


def room_label(flat):
    n = int(flat.get("rooms") or 0)
    return "Студия" if n == 0 else f"{n}-комнатная квартира"


def image_urls(flat, plan_urls, project_photos):
    # Apply the denylist at the final offer-image boundary as a second safeguard.
    return [
        url for url in dict.fromkeys(project_photos + plan_urls.get(str(flat.get("id")), []))
        if url not in EXCLUDED_IMAGE_URLS
    ]


def find_project_marketing(payload, project):
    """Find project metadata even if marketing.json nests its records differently."""
    candidates = []
    def walk(value, parent_key=""):
        if isinstance(value, dict):
            ids = {str(value.get(k)) for k in ("psk_info_id", "project_id", "projectId", "id") if value.get(k) is not None}
            ids.update(str(value.get(k)) for k in ("project", "projectId") if value.get(k) is not None)
            names = {clean(value.get(k)).casefold() for k in ("name", "title", "slug", "key", "project_name") if value.get(k)}
            names.add(clean(parent_key).casefold())
            if str(project["id"]) in ids or str(project["id"]) in names or project["name"].casefold() in names or project["key"].casefold() in names:
                candidates.append(value)
            for key, child in value.items():
                walk(child, key)
        elif isinstance(value, list):
            for child in value:
                walk(child, parent_key)
    walk(payload)
    return candidates[0] if candidates else None


def project_photo_urls(record, project_key=None):
    if not record:
        return []
    # marketing.json is the source of truth for creative materials. Prefer
    # its curated project photo gallery; use advantage images only if the
    # gallery itself is empty.
    media = record.get("media") if isinstance(record, dict) else {}
    urls = list(media.get("photos", [])) if isinstance(media, dict) else []
    if not urls:
        for item in record.get("advantages", []) if isinstance(record, dict) else []:
            if isinstance(item, dict):
                urls.extend(item.get("images", []))
    excluded = EXCLUDED_PROJECT_PHOTOS.get(project_key, set())
    return [url for url in dict.fromkeys(urls) if isinstance(url, str) and url.startswith("https://") and url not in excluded]


def prepare_plan_urls(flats, output_dir, public_base_url):
    result = {}
    audit_rows = []
    reused = converted = 0
    base = public_base_url.rstrip("/")
    for flat in flats:
        flat_id = str(flat.get("id"))
        result[flat_id] = []
        for field, suffix in (("plan", "plan"), ("floor_plan", "floor")):
            source = flat.get(field)
            if not isinstance(source, str) or not source.startswith("https://"):
                continue
            filename = f"{flat_id}_{suffix}.jpg"
            target = output_dir / "images" / "plans" / filename
            if target.is_file():
                ok, message, size = audit_jpeg(target)
                if ok:
                    message = "Готовый JPG проверен и повторно использован"
                    reused += 1
                else:
                    ok, message, size = convert_svg(source, target)
                    converted += 1
            else:
                ok, message, size = convert_svg(source, target)
                converted += 1
            audit_rows.append({
                "label": f"лот {flat_id}, {suffix}",
                "source": source,
                "relative_path": filename,
                "preview_path": f"images/plans/{filename}",
                "ok": ok,
                "message": message,
                "size": size,
            })
            if ok:
                result[flat_id].append(f"{base}/images/plans/{filename}")
            else:
                print(f"Ошибка планировки {flat_id} ({field}): {message}", file=sys.stderr)
    report = output_dir / "plan-audit.html"
    write_report(audit_rows, report)
    print(f"Аудит планировок: {sum(row['ok'] for row in audit_rows)}/{len(audit_rows)} успешно; JPG переиспользовано: {reused}, создано заново: {converted}; отчет {report}")
    audit_ok = all(row["ok"] for row in audit_rows)
    return result, audit_ok


def description(flat, project, project_record=None):
    area = float(flat.get("area") or 0)
    floor = flat.get("floor")
    floors = flat.get("max_floor")
    building = clean(flat.get("building"))
    rooms = int(flat.get("rooms") or 0)
    is_apartment = flat.get("type") == "apartments"
    if rooms == 0:
        unit = "апартаменты-студия" if is_apartment else "квартира-студия"
    elif is_apartment:
        unit = f"{rooms}-комнатные апартаменты"
    else:
        unit = f"{rooms}-комнатная квартира"
    unit_verb = "расположены" if is_apartment else "расположена"
    unit_noun = "Апартаменты" if is_apartment else "Квартира"
    unit_transfer_verb = "передаются" if is_apartment else "передается"
    area_text = f"{area:g}".replace(".", ",")
    intro = f"{unit.capitalize()} площадью {area_text} кв. м"
    if floor:
        floor_detail = f"на {floor}-м этаже"
        if floors:
            floor_detail += f" {floors}-этажного"
            floor_detail += f" корпуса {building}" if building else " дома"
        elif building:
            floor_detail += f" корпуса {building}"
        intro += f" {unit_verb} {floor_detail}."
    else:
        intro += "."
        if building:
            intro += f" Корпус {building}."
    text = intro
    finishing = clean(flat.get("finishing"))
    if finishing:
        finish_lower = finishing.lower()
        if "без отделки" in finish_lower:
            text += f" {unit_noun} {unit_transfer_verb} без отделки."
        elif "с отделкой" in finish_lower or finish_lower in {"чистовая", "чистовая отделка"}:
            text += f" {unit_noun} {unit_transfer_verb} с отделкой."
        else:
            text += f" {unit_noun} {unit_transfer_verb} с отделкой: {finish_lower}."
    year, quarter = flat.get("completion_year"), flat.get("completion_quarter")
    if year and quarter:
        quarter_names = {1: "I", 2: "II", 3: "III", 4: "IV"}
        try:
            quarter_name = quarter_names.get(int(quarter))
        except (TypeError, ValueError):
            quarter_name = None
        if quarter_name:
            text += f" Плановый срок сдачи корпуса - {quarter_name} квартал {year} года."
    marketing = project_record.get("_marketing", {}) if isinstance(project_record, dict) else {}
    overview = clean(marketing.get("description") or marketing.get("description_short"))
    if not overview:
        overview = PROJECT_DESCRIPTIONS.get(project["id"], ("", ""))[0]
    usps = marketing.get("usps", []) if isinstance(marketing, dict) else []
    highlights = []
    for item in usps[:5] if isinstance(usps, list) else []:
        if isinstance(item, dict) and item.get("title") and item.get("text"):
            highlights.append(f"{clean(item['title'])}: {clean(item['text'])}")
    infrastructure = marketing.get("infrastructure", []) if isinstance(marketing, dict) else []
    location_parts = []
    for item in infrastructure[:4] if isinstance(infrastructure, list) else []:
        if isinstance(item, dict) and item.get("title"):
            detail = f" - {clean(item.get('time'))}" if item.get("time") else ""
            location_parts.append(f"{clean(item['title'])}{detail}")
    location = "; ".join(location_parts)
    if not location:
        location = PROJECT_DESCRIPTIONS.get(project["id"], ("", ""))[1]
    text += f"\n\nО ПРОЕКТЕ\n{overview} Проект «{project['name']}» реализует ГК «ПСК», надежный застройщик Санкт-Петербурга."
    if highlights:
        text += "\n\nОСОБЕННОСТИ ПРОЕКТА\n" + "; ".join(highlights) + "."
    if location:
        text += f"\n\nРАСПОЛОЖЕНИЕ И ИНФРАСТРУКТУРА\n{location}"
    text += f"\n\nАктуальные цены, наличие и планировки смотрите на официальном сайте ГК «ПСК»: {SITE}/flats/{flat['id']}."
    return text


def add_location(parent, project):
    loc = add(parent, "location", "")
    add(loc, "country", "Россия")
    add(loc, "locality-name", "Санкт-Петербург")
    add(loc, "address", project["address"])
    metro = add(loc, "metro", "")
    add(metro, "name", project["metro"])


def add_location_yrl(parent, project):
    loc = add_yrl(parent, "location", "")
    add_yrl(loc, "country", "Россия")
    add_yrl(loc, "locality-name", "Санкт-Петербург")
    add_yrl(loc, "address", project["address"])
    metro = add_yrl(loc, "metro", "")
    add_yrl(metro, "name", project["metro"])


def build_yandex(flats, project, project_record, now, plan_urls, photos):
    root = ET.Element(f"{{{YRL_NS}}}realty-feed")
    add_yrl(root, "generation-date", now.strftime("%Y-%m-%dT%H:%M:%S+03:00"))
    for f in flats:
        offer = add_yrl(root, "offer", internal_id=f.get("id"))
        add_yrl(offer, "type", "продажа")
        add_yrl(offer, "property-type", "жилая")
        add_yrl(offer, "category", "квартира")
        add_yrl(offer, "url", f"{SITE}/flats/{f['id']}")
        add_yrl(offer, "creation-date", now.strftime("%Y-%m-%dT%H:%M:%S+03:00"))
        add_location(offer, project)
        add_yrl(offer, "deal-status", "первичная продажа")
        price = add_yrl(offer, "price", "")
        add_yrl(price, "value", price_of(f))
        add_yrl(price, "currency", "RUR")
        area = add_yrl(offer, "area", "")
        add_yrl(area, "value", round(float(f.get("area") or 0), 2))
        add_yrl(area, "unit", "кв. м")
        rooms = int(f.get("rooms") or 0)
        if rooms:
            add_yrl(offer, "rooms", rooms)
        else:
            add_yrl(offer, "studio", "да")
        add_yrl(offer, "new-flat", "да")
        if f.get("floor"):
            add_yrl(offer, "floor", f["floor"])
        if f.get("max_floor"):
            add_yrl(offer, "floors-total", f["max_floor"])
        add_yrl(offer, "building-name", project["name"])
        if f.get("building"):
            add_yrl(offer, "building-section", f"корпус {clean(f.get('building'))}")
        year, quarter = f.get("completion_year"), f.get("completion_quarter")
        add_yrl(offer, "built-year", year)
        add_yrl(offer, "ready-quarter", quarter)
        state = "hand-over" if year and quarter and (int(year), int(quarter)) <= (now.year, (now.month - 1) // 3 + 1) else "unfinished"
        add_yrl(offer, "building-state", state)
        add_yrl(offer, "apartments", "да" if f.get("type") == "apartments" else "нет")
        for url in image_urls(f, plan_urls, photos):
            add_yrl(offer, "image", url)
        agent = add_yrl(offer, "sales-agent", "")
        add_yrl(agent, "category", "застройщик")
        add_yrl(agent, "organization", "ГК «ПСК»")
        add_yrl(agent, "phone", CONTACT_PHONE)
        add_yrl(agent, "url", project["url"])
        add_yrl(offer, "description", description(f, project, project_record))
    return root


def build_domclick(flats, project, project_record, now, plan_urls, photos):
    """Build the Domclick new-build YRL feed.

    Domclick's new-build importer uses the Yandex Realty XML vocabulary. The
    feed is kept separate from the Yandex export so its contract can evolve
    without changing the existing marketplace feeds.
    """
    root = ET.Element(f"{{{YRL_NS}}}realty-feed")
    add_yrl(root, "generation-date", now.strftime("%Y-%m-%dT%H:%M:%S+03:00"))
    project_year = (project_record or {}).get("completion_year") or (project_record or {}).get("completion_year_max")
    project_quarter = (project_record or {}).get("completion_quarter") or (project_record or {}).get("completion_quarter_max")
    for f in flats:
        offer = add_yrl(root, "offer", internal_id=f.get("id"))
        add_yrl(offer, "type", "продажа")
        add_yrl(offer, "property-type", "жилая")
        add_yrl(offer, "category", "квартира")
        add_yrl(offer, "url", f"{SITE}/flats/{f['id']}")
        add_yrl(offer, "creation-date", now.strftime("%Y-%m-%dT%H:%M:%S+03:00"))
        add_location_yrl(offer, project)
        add_yrl(offer, "deal-status", "первичная продажа")
        price = add_yrl(offer, "price", "")
        add_yrl(price, "value", price_of(f))
        add_yrl(price, "currency", "RUR")
        add_yrl(offer, "new-flat", "да")
        rooms = int(f.get("rooms") or 0)
        if rooms:
            add_yrl(offer, "rooms", rooms)
        else:
            add_yrl(offer, "studio", "да")
        add_yrl(offer, "apartments", "да" if f.get("type") == "apartments" else "нет")
        if f.get("floor") is not None:
            add_yrl(offer, "floor", f["floor"])
        if f.get("max_floor") is not None:
            add_yrl(offer, "floors-total", f["max_floor"])
        add_yrl(offer, "building-name", project["name"])
        if f.get("building"):
            add_yrl(offer, "building-section", f"корпус {clean(f['building'])}")
        year = f.get("completion_year") or project_year
        quarter = f.get("completion_quarter") or project_quarter
        add_yrl(offer, "built-year", year)
        add_yrl(offer, "ready-quarter", quarter)
        try:
            handover = year and quarter and (int(year), int(quarter)) <= (now.year, (now.month - 1) // 3 + 1)
        except (TypeError, ValueError):
            handover = False
        add_yrl(offer, "building-state", "hand-over" if handover else "unfinished")
        area = add_yrl(offer, "area", "")
        add_yrl(area, "value", round(float(f.get("area") or 0), 2))
        add_yrl(area, "unit", "кв. м")
        # Domclick expects the first image to be the apartment plan when one exists.
        images = list(dict.fromkeys(plan_urls.get(str(f.get("id")), []) + photos))
        for url in images:
            add_yrl(offer, "image", url, tag="plan" if url in plan_urls.get(str(f.get("id")), []) else None)
        agent = add_yrl(offer, "sales-agent", "")
        add_yrl(agent, "name", "Отдел продаж")
        add_yrl(agent, "phone", CONTACT_PHONE)
        add_yrl(agent, "category", "застройщик")
        add_yrl(agent, "organization", "ГК «ПСК»")
        add_yrl(agent, "url", project["url"])
        add_yrl(offer, "description", description(f, project, project_record))
    return root


def build_avito(flats, project, project_record, plan_urls, photos):
    root = ET.Element("Ads", formatVersion="3", target="Avito.ru")
    for f in flats:
        ad = add(root, "Ad", "")
        add(ad, "Id", f.get("id"))
        add(ad, "Category", "Недвижимость")
        add(ad, "OperationType", "Продам")
        add(ad, "MarketType", "Новостройка")
        add(ad, "ObjectType", "Квартира")
        add(ad, "Title", f"{room_label(f)} в ЖК «{project['name']}» от ГК «ПСК»")
        add(ad, "Description", description(f, project, project_record))
        add(ad, "Price", price_of(f))
        add(ad, "Address", project["address"])
        add(ad, "RoomType", "Студия" if int(f.get("rooms") or 0) == 0 else "Раздельные")
        add(ad, "Rooms", int(f.get("rooms") or 0))
        add(ad, "Square", round(float(f.get("area") or 0), 2))
        add(ad, "Floor", f.get("floor"))
        add(ad, "Floors", f.get("max_floor"))
        add(ad, "HouseType", "Монолитный")
        add(ad, "ContactMethod", "По телефону")
        add(ad, "ContactPhone", CONTACT_PHONE)
        images = add(ad, "Images", "")
        for url in image_urls(f, plan_urls, photos):
            add(images, "Image", url=url)
        add(ad, "Url", f"{SITE}/flats/{f['id']}")
    return root


def build_cian(flats, project, project_record, plan_urls, project_photos):
    root = ET.Element("Feed")
    add(root, "Feed_Version", "2")
    for f in flats:
        obj = add(root, "Object", "")
        add(obj, "ExternalId", f.get("id"))
        add(obj, "Category", "Новостройка")
        add(obj, "DealType", "Продажа")
        add(obj, "Description", description(f, project, project_record))
        add(obj, "Address", project["address"])
        add(obj, "Price", price_of(f))
        add(obj, "Currency", "RUB")
        add(obj, "Rooms", int(f.get("rooms") or 0))
        add(obj, "IsStudio", "true" if int(f.get("rooms") or 0) == 0 else "false")
        add(obj, "TotalArea", round(float(f.get("area") or 0), 2))
        add(obj, "FloorNumber", f.get("floor"))
        add(obj, "BuildingFloors", f.get("max_floor"))
        add(obj, "IsApartments", "true" if f.get("type") == "apartments" else "false")
        phones = add(obj, "Phones", "")
        phone = add(phones, "PhoneSchema", "")
        add(phone, "CountryCode", "7")
        add(phone, "Number", "8126403838")
        building = add(obj, "JKSchema", "")
        add(building, "Name", project["name"])
        house = add(building, "House", "")
        add(house, "Name", f"Корпус {clean(f.get('building'))}" if f.get("building") else "")
        flat = add(building, "Flat", "")
        add(flat, "FlatNumber", f.get("number"))
        add(obj, "Url", f"{SITE}/flats/{f['id']}")
        photos = add(obj, "Photos", "")
        for url in image_urls(f, plan_urls, project_photos):
            photo = add(photos, "Photo", "")
            add(photo, "FullUrl", url)
        terms = add(obj, "BargainTerms", "")
        add(terms, "Price", price_of(f))
        add(terms, "Currency", "RUB")
    return root


def write_xml(root, path):
    ET.indent(root, space="  ")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    ET.ElementTree(root).write(tmp, encoding="UTF-8", xml_declaration=True)
    tmp.replace(path)


def write_index(output_dir, stats):
    nash_base = os.environ.get("NASH_DOMRF_BASE_URL", "http://localhost:3419").rstrip("/")
    service_labels = {"domclick": "Домклик", "nash_domrf": "Наш дом РФ", "yandex": "Яндекс", "avito": "Авито", "cian": "ЦИАН"}
    inventory = stats.get("inventory", {})
    payload = [{
        "key": p["key"], "name": p["name"],
        "count": stats.get(("domclick", p["key"]), 0),
        "cover": f"covers/{p['key']}.jpg",
        "feeds": {
            "domclick": f"feeds/domclick/{p['key']}.xml",
            "nash_domrf": f"{nash_base}/feeds/{p['key']}.xml",
            "yandex": f"feeds/yandex/{p['key']}.xml",
            "avito": f"feeds/avito/{p['key']}.xml",
            "cian": f"feeds/cian/{p['key']}.xml",
        },
    } for p in PROJECTS]
    page = '''<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Модуль фидов · ГК «ПСК»</title><style>
@font-face{font-family:PSKDisplay;src:url('brand/bebas-neue-bold.woff')}@font-face{font-family:PSKSuisse;src:url('brand/suisse-intl.woff')} :root{--ink:#373a41;--red:#c62a2d;--red-dark:#9e1d23;--line:#dedee0;--mist:#f3f3f3;--white:#fff;--muted:#6d7077}*{box-sizing:border-box}body{margin:0;background:var(--mist);color:var(--ink);font:16px/1.45 PSKSuisse,Arial,sans-serif}a{color:inherit}.shell{width:min(1392px,calc(100% - 96px));margin:auto}.masthead{background:#fff;border-bottom:1px solid var(--line)}.masthead-inner{min-height:70px;display:flex;align-items:stretch}.brand{display:flex;align-items:center;padding-right:28px}.brand img{width:70px}.tabs{display:flex}.tabs a,.site-link{display:flex;align-items:center;padding:0 23px;text-decoration:none;font:700 1.15rem/1 PSKDisplay,Arial}.tabs a{border-left:1px solid var(--line)}.tabs a:hover,.site-link:hover{background:var(--mist);color:var(--red-dark)}.site-link{margin-left:auto;padding-right:0}.intro{display:grid;grid-template-columns:1fr 1fr;margin-top:30px;background:#fff;min-height:390px}.intro-copy{padding:clamp(24px,4vw,58px);display:flex;flex-direction:column;justify-content:center}.eyebrow{font-size:.73rem;font-weight:700;letter-spacing:.12em;text-transform:uppercase}.eyebrow span{display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--red);margin-right:5px}h1,h2{font-family:PSKDisplay,Arial Narrow,sans-serif;font-weight:700;margin:0}h1{margin:14px 0;font-size:clamp(3.8rem,7vw,7.2rem);line-height:.86;letter-spacing:-.025em}.updated{color:var(--muted);font-size:.88rem}.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:30px 0 0}.stats div{border-top:3px solid var(--line);padding-top:10px;display:flex;flex-direction:column-reverse}.stats div:first-child{border-color:var(--red)}.stats div:nth-child(2){border-color:var(--ink)}.stats dd{margin:0;font:700 clamp(2.2rem,4.7vw,4.4rem)/1 PSKDisplay}.stats dt{font-size:.78rem;color:var(--muted)}.hero{position:relative;display:flex;align-items:flex-end;min-height:260px;overflow:hidden;background:var(--ink);color:#fff;text-decoration:none}.hero img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:.76}.hero:after{content:'';position:absolute;inset:0;background:linear-gradient(0deg,#18171ae6,transparent 58%)}.hero-caption{position:relative;z-index:1;display:flex;justify-content:space-between;align-items:flex-end;width:100%;padding:28px 32px}.hero-caption strong{display:block;margin-top:5px;font:700 2.8rem/1 PSKDisplay}.hero-arrow{background:var(--red);border-radius:50%;width:41px;height:41px;display:grid;place-items:center}.section-title{margin:44px 0 16px;display:flex;align-items:baseline;justify-content:space-between;gap:12px}.section-title p{color:var(--muted);font-size:.88rem}.toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:16px}.search,.filter{min-height:42px;border:1px solid var(--line);border-radius:0;background:#fff;padding:8px 12px;font:inherit}.search{flex:1;min-width:230px}.filter{font-size:.9rem}.project-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.project-card{border:1px solid var(--line);background:#fff;overflow:hidden;animation:rise .4s both}.project-card:hover{border-color:var(--red);transform:translateY(-2px);transition:.2s}.cover{width:100%;aspect-ratio:2.2;object-fit:cover;background:var(--line);display:block}.project-label{display:block;padding:14px}.project-label strong{display:flex;justify-content:space-between;gap:5px;font:700 1.75rem/1 PSKDisplay}.project-label small{display:block;margin-top:7px;color:var(--muted);font-size:.76rem}.links{display:flex;gap:6px;flex-wrap:wrap;padding:0 14px 15px}.links a{border:1px solid var(--line);padding:7px 8px;text-decoration:none;font-size:.73rem;font-weight:700}.links a.primary{border-color:var(--red);background:var(--red);color:#fff}.links a.domrf{border-color:var(--ink);background:var(--ink);color:#fff}.links a:hover{background:var(--mist);color:var(--ink)}.empty{padding:24px;color:var(--muted)}.footer{display:flex;justify-content:space-between;gap:10px;padding:20px 0;margin-top:42px;border-top:1px solid var(--line);font-size:.86rem;color:var(--muted)}@keyframes rise{from{opacity:0;transform:translateY(7px)}to{opacity:1;transform:none}}@media(max-width:980px){.shell{width:calc(100% - 48px)}.project-grid{grid-template-columns:repeat(3,1fr)}}@media(max-width:640px){.shell{width:calc(100% - 28px)}.masthead-inner{min-height:58px}.brand{padding-right:12px}.brand img{width:53px}.tabs a,.site-link{padding:0 10px;font-size:1rem}.site-link{display:none}.intro{grid-template-columns:1fr;margin-top:14px}.intro-copy{padding:22px 18px}.stats{margin-top:21px}.hero{min-height:190px}.hero-caption{padding:15px 18px}.hero-caption strong{font-size:2rem}.project-grid{grid-template-columns:repeat(2,1fr);gap:8px}.project-label{padding:10px 8px}.links{padding-inline:8px}}
</style></head><body><header class="masthead"><div class="shell masthead-inner"><a class="brand" href="#top" aria-label="ГК ПСК"><img src="brand/psk.svg" alt="ПСК"></a><nav class="tabs"><a href="#projects">Проекты</a><a href="#services">Сервисы</a><a href="plan-audit.html">Аудит JPG</a></nav><a class="site-link" href="https://psk-info.ru/" target="_blank" rel="noopener">Сайт ПСК ↗</a></div></header><main class="shell" id="top"><section class="intro"><div class="intro-copy"><p class="eyebrow"><span></span> Модуль продаж</p><h1>Фиды<br>ПСК</h1><p id="updated" class="updated">Обновление ежедневно в 06:00 МСК</p><dl class="stats" id="stats"></dl></div><a class="hero" href="#projects"><img src="covers/assambleya.jpg" alt="Ассамблея"><span class="hero-caption"><span><small>Проекты ГК «ПСК»</small><strong>Ассамблея</strong></span><span class="hero-arrow">↗</span></span></a></section><section id="projects"><div class="section-title"><h2>Проекты ПСК</h2><p id="summary"></p></div><div class="toolbar"><input id="search" class="search" placeholder="Найти ЖК…" aria-label="Поиск по ЖК"><select id="filter" class="filter" aria-label="Фильтр"><option value="all">Все проекты</option><option value="active">Есть свободные лоты</option><option value="empty">Нет свободных лотов</option></select></div><div id="grid" class="project-grid"></div></section><footer class="footer" id="services"><span>Источник: <a href="__FLATS_URL__">официальный API ПСК</a></span><span><a href="plan-audit.html">Проверка планировок</a> · обновлено __STAMP__</span></footer></main><script>const items=__DATA__;const labels=__LABELS__;const grid=document.querySelector('#grid');const search=document.querySelector('#search');const filter=document.querySelector('#filter');const summary=document.querySelector('#summary');const fmt=new Intl.NumberFormat('ru-RU');const serviceClass=k=>k==='domclick'?'primary':k==='nash_domrf'?'domrf':'';function render(){const q=search.value.toLowerCase().trim();const f=filter.value;const rows=items.filter(x=>(!q||x.name.toLowerCase().includes(q))&&(f==='all'||(f==='active'?x.count>0:x.count===0)));summary.textContent=`${rows.length} проектов · ${fmt.format(rows.reduce((n,x)=>n+x.count,0))} лотов`;grid.innerHTML=rows.length?rows.map((x,i)=>`<article class="project-card" style="animation-delay:${i*35}ms"><img class="cover" src="${x.cover}" alt="" loading="lazy"><div class="project-label"><strong>${x.name}<span>↘</span></strong><small>${x.count?fmt.format(x.count)+' свободных лотов':'Нет свободных лотов в последнем обновлении'}</small></div><div class="links">${Object.entries(x.feeds).map(([k,url])=>`<a class="${serviceClass(k)}" href="${url}" target="_blank" rel="noopener">${labels[k]}</a>`).join('')}</div></article>`).join(''):'<div class="empty">Ничего не найдено</div>'}function init(){const total=items.reduce((n,x)=>n+x.count,0);document.querySelector('#stats').innerHTML=`<div><dt>Проекты</dt><dd>${items.length}</dd></div><div><dt>Лоты в XML</dt><dd>${fmt.format(total)}</dd></div><div><dt>Сервисы</dt><dd>5</dd></div>`;render()}search.addEventListener('input',render);filter.addEventListener('change',render);init();</script></body></html>'''
    page = page.replace("<h1>Фиды<br>ПСК</h1>", "<h1>Автоматическая<br>выгрузка<br>фидов</h1>")
    page = page.replace(
        '<a class="site-link" href="https://psk-info.ru/" target="_blank" rel="noopener">Сайт ПСК ↗</a>',
        '<div class="site-links"><a class="site-link" href="https://psk-info.ru/" target="_blank" rel="noopener">Сайт ПСК ↗</a><a class="site-link" href="https://t.me/psk_spb" target="_blank" rel="noopener">Telegram ↗</a></div>',
    )
    page = page.replace(
        '<a class="hero" href="#projects"><img src="covers/assambleya.jpg" alt="Ассамблея"><span class="hero-caption"><span><small>Проекты ГК «ПСК»</small><strong>Ассамблея</strong></span><span class="hero-arrow">↗</span></span></a>',
        '<div class="hero"><video autoplay muted loop playsinline preload="metadata" aria-label="Маркетинговое видео ГК ПСК"><source src="https://storage.yandexcloud.net/psk-media/media/company/file/5d12404b825ae51b58fcf0171887ba36983919af.mp4" type="video/mp4"></video><span class="hero-caption"><span><small>ГК «ПСК»</small><strong>Автоматическая<br>выгрузка</strong></span><span class="hero-arrow">↗</span></span></div>',
    )
    page = page.replace(
        ".hero img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:.76}",
        ".hero img,.hero video{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:.76}",
    )
    page = page.replace(
        "function init(){const total=items.reduce((n,x)=>n+x.count,0);document.querySelector('#stats').innerHTML=`<div><dt>Проекты</dt><dd>${items.length}</dd></div><div><dt>Лоты в XML</dt><dd>${fmt.format(total)}</dd></div><div><dt>Сервисы</dt><dd>5</dd></div>`;render()}",
        "function init(){document.querySelector('#stats').innerHTML=`<div><dt>В продаже</dt><dd>__FREE__</dd></div><div><dt>Забронировано</dt><dd>__BOOKED__</dd></div><div><dt>Проекты</dt><dd>${items.length}</dd></div>`;render()}",
    )
    page = page.replace(".site-link{margin-left:auto;padding-right:0}", ".site-links{margin-left:auto;display:flex}.site-link{padding-right:0;margin-left:20px}")
    page = page.replace(".site-link{display:none}", ".site-links{display:flex;flex-direction:column;justify-content:center;gap:3px}.site-links .site-link{padding:0!important;margin:0!important;font-size:.7rem}")
    page = page.replace("__DATA__", json.dumps(payload, ensure_ascii=False)).replace("__LABELS__", json.dumps(service_labels, ensure_ascii=False)).replace("__FLATS_URL__", FLATS_URL).replace("__STAMP__", datetime.now(MSK).strftime('%d.%m.%Y, %H:%M МСК')).replace("__FREE__", str(inventory.get("free", 0))).replace("__BOOKED__", str(inventory.get("booked", 0)))
    (output_dir / "index.html").write_text(page, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Генерация XML-фидов по проектам ПСК")
    parser.add_argument("--output", type=Path, default=ROOT, help="Папка для index.html и feeds/")
    parser.add_argument("--flats-url", default=FLATS_URL, help="URL JSON-каталога квартир")
    parser.add_argument("--projects-url", default=PROJECTS_URL, help="URL JSON-каталога проектов")
    parser.add_argument("--marketing-url", default=MARKETING_URL, help="URL JSON-маркетинговых материалов")
    parser.add_argument("--public-base-url", default=os.environ.get("PUBLIC_BASE_URL", DEFAULT_PUBLIC_BASE_URL), help="Публичный корень каталога для абсолютных URL изображений")
    args = parser.parse_args()

    try:
        flats = valid_flats(fetch_json(args.flats_url))
        catalog = project_catalog(fetch_json(args.projects_url))
        try:
            marketing = fetch_json(args.marketing_url)
        except Exception as exc:
            print(f"Предупреждение: marketing.json недоступен, используются фото из API проектов: {exc}", file=sys.stderr)
            marketing = {}
    except Exception as exc:
        print(f"Не удалось загрузить API-данные: {exc}", file=sys.stderr)
        return 2

    now = datetime.now(MSK)
    stats = {}
    selected_by_project = {
        project["key"]: [f for f in flats if f.get("project") == project["id"] and is_free(f) and price_of(f) > 0]
        for project in PROJECTS
    }
    all_selected = [flat for selected in selected_by_project.values() for flat in selected]
    project_ids = {project["id"] for project in PROJECTS}
    inventory = [flat for flat in flats if flat.get("project") in project_ids and price_of(flat) > 0]
    stats["inventory"] = {
        "free": sum(1 for flat in inventory if is_free(flat)),
        "booked": sum(1 for flat in inventory if is_booked(flat)),
    }
    plan_urls, plans_passed = prepare_plan_urls(all_selected, args.output, args.public_base_url)
    if not plans_passed:
        print("Предрелизный аудит планировок не пройден: XML-фиды не публикуются", file=sys.stderr)
        return 3
    for project in PROJECTS:
        selected = selected_by_project[project["key"]]
        if not selected:
            print(f"Предупреждение: {project['name']}: нет свободных квартир с ценой", file=sys.stderr)
        record = catalog.get(project["id"])
        marketing_record = find_project_marketing(marketing, project) or record
        photos = project_photo_urls(marketing_record, project["key"])
        content_record = dict(record or {})
        if marketing_record and marketing_record is not record:
            content_record["_marketing"] = marketing_record
        if not photos:
            print(f"Предупреждение: {project['name']}: фотографии проекта не найдены в marketing.json", file=sys.stderr)
        builders = {
            "domclick": lambda rows, p, rec, now: build_domclick(rows, p, rec, now, plan_urls, photos),
            "yandex": lambda rows, p, rec, now: build_yandex(rows, p, rec, now, plan_urls, photos),
            "avito": lambda rows, p, rec: build_avito(rows, p, rec, plan_urls, photos),
            "cian": lambda rows, p, rec: build_cian(rows, p, rec, plan_urls, photos),
        }
        for portal, builder in builders.items():
            path = args.output / "feeds" / portal / f"{project['key']}.xml"
            write_xml(builder(selected, project, content_record, now) if portal in {"domclick", "yandex"} else builder(selected, project, content_record), path)
            stats[(portal, project["key"])] = len(selected)
            print(f"{path.relative_to(args.output)}: {len(selected)} лотов")
    write_index(args.output, stats)
    print(f"Главная страница обновлена: {args.output / 'index.html'}")
    print(f"JPG-планировки и аудит доступны по адресу {args.public_base_url.rstrip('/')}/plan-audit.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
