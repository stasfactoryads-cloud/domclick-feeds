#!/usr/bin/env python3
"""Build the Nash.Dom.RF feed snapshot and local viewer data from the PSK API."""

import argparse
import csv
import json
import os
import re
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from plans import PLAN_NAME, prepare_plans, supported


ROOT = Path(__file__).resolve().parent
FLATS_URL = "https://raw.githubusercontent.com/stasfactoryads-cloud/psk-official-data/main/api/flats.json"
CATALOG_PREFIX = "window.feedCatalog = "
DEFAULT_IMAGE_BASE = "http://localhost:3419"
STATUSES = {"Свободно": "free", "Бронь": "booked"}
FINISHES = {"Без отделки": "none", "Предчистовая": "white-box", "С отделкой": "fine-finish"}
REASONS = {
    "assignment": "Переуступка",
    "no_object": "Нужна привязка к дому ЕИСЖС и декларации",
    "no_match": "Номер, этаж или площадь расходятся с декларацией",
    "ambiguous": "Несколько совпадений по декларациям",
    "plan_conversion": "Планировка не прошла проверку JPG",
    "duplicate": "Повтор идентификатора помещения",
    "invalid": "Нет статуса, цены, площади или ссылки на планировку",
}


def fetch(url):
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "PSK-DomRF-Feed/1.0"})
    with urllib.request.urlopen(request, timeout=45) as response:
        return json.load(response)


def catalog_rows(payload, key):
    rows = payload if isinstance(payload, list) else payload.get(key, payload.get("results"))
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"Пустой каталог {key}")
    if isinstance(payload, dict) and (payload.get("next") or payload.get("count", len(rows)) != len(rows)):
        raise ValueError(f"Неполный каталог {key}")
    return rows


def https(value):
    parts = urlsplit(value or "")
    return parts.scheme == "https" and bool(parts.hostname)


def image_base(value):
    parts = urlsplit(value)
    valid_path = parts.path in {"", "/"} or bool(
        re.fullmatch(r"/[a-zA-Z0-9._~-]+(?:/[a-zA-Z0-9._~-]+)*", parts.path)
    )
    if (parts.scheme not in {"https", "http"} or not parts.hostname or not valid_path
            or parts.query or parts.fragment or parts.username is not None
            or not re.fullmatch(r"[a-zA-Z0-9.\[\]:-]+", parts.netloc)):
        raise ValueError("Укажите адрес сервера планировок, например https://feeds.example.ru")
    _ = parts.port
    return value.rstrip("/")


def positive(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() and number > 0 else None


def rubles(number):
    return int(number.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def clean(value):
    return " ".join(str(value or "").replace("ё", "е").replace("Ё", "Е").replace("—", "–").split())


def element(parent, name, value=None, **attributes):
    child = ET.SubElement(parent, name, attributes)
    child.text = str(value) if value is not None else None
    return child


def build_xml(project, groups, objects, base):
    root = ET.Element("complexes")
    complex_ = element(root, "complex")
    element(complex_, "name", project["name"])
    coords = project.get("coords", "").split(",")
    if len(coords) == 2 and all(re.fullmatch(r"-?\d+(?:\.\d+)?", coord) for coord in coords):
        element(complex_, "latitude", coords[0])
        element(complex_, "longitude", coords[1])
    if project["address"]:
        element(complex_, "address", project["address"])
    houses = element(complex_, "objects")
    for object_id, rows in groups.items():
        house = element(houses, "object")
        element(house, "external_id", object_id)
        flats = element(house, "flats")
        for row in rows:
            flat = element(flats, "flat")
            element(flat, "entrance", row["entrance"])
            element(flat, "floor", row["floor"])
            element(flat, "status", row["status"])
            element(flat, "living", str(row["living"]).lower())
            element(flat, "number", row["number"])
            if row["living"] and row["rooms"] is not None:
                element(flat, "is_studio", str(row["rooms"] == 0).lower())
            element(flat, "price", row["price"])
            element(flat, "price_per_square_meter", row["meter"])
            if row["state"]:
                element(flat, "state", row["state"])
            element(element(flat, "images"), "image", f'{base}/{row["plan"]}', type="layout")
    validate_xml(root, objects, base)
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"


def validate_xml(root, objects, base):
    complex_ = root.find("complex")
    assert root.tag == "complexes" and len(root) == 1
    assert [child.tag for child in complex_] == [
        tag for tag in ("name", "latitude", "longitude", "address", "objects")
        if complex_.find(tag) is not None
    ]
    accepted_order = ("entrance", "floor", "status", "living", "number", "is_studio",
                      "price", "price_per_square_meter", "state", "images")
    required = set(accepted_order) - {"living", "is_studio", "state"}
    ids, identities = set(), set()
    for house in complex_.find("objects"):
        object_id = int(house.findtext("external_id"))
        assert [tag.tag for tag in house] == ["external_id", "flats"]
        assert object_id in objects and object_id not in ids and len(house.find("flats"))
        ids.add(object_id)
        for flat in house.find("flats"):
            tags = [tag.tag for tag in flat]
            assert required <= set(tags) and tags == [tag for tag in accepted_order if tag in tags]
            assert flat.findtext("status") in STATUSES.values()
            assert all(int(flat.findtext(tag)) > 0 for tag in ("price", "price_per_square_meter"))
            image = flat.find("images/image")
            prefix = f"{base}/plans/"
            assert image.attrib == {"type": "layout"} and image.text.startswith(prefix)
            assert PLAN_NAME.fullmatch(image.text[len(prefix):])
            identity = (object_id, flat.findtext("number"), int(flat.findtext("floor")), flat.findtext("entrance"))
            assert identity not in identities
            identities.add(identity)
    assert ids


def build_row(flat, entries, candidates, plans):
    floor, number = flat.get("floor"), str(flat.get("number") or "").strip()
    price, area = positive(flat.get("price")), positive(flat.get("area"))
    plan, status = flat.get("plan"), STATUSES.get(flat.get("status"))
    converted = plans.get(plan, {}).get("file")
    row = {
        "id": flat["id"], "building": flat["building"], "number": number, "floor": floor,
        "area": float(area) if area else None, "price": rubles(price) if price else None,
        "meter": rubles(price / area) if price and area else None,
        "plan": f"plans/{converted}" if converted else "", "planSource": plan if https(plan) else "",
        "rooms": flat.get("rooms"), "status": status, "living": flat["type"] == "flat",
        "state": FINISHES.get(flat.get("finishing")), "sourceStatus": flat.get("status"),
    }
    if flat.get("assignment"):
        return dict(row, reason="assignment")
    if not (status and row["price"] and row["meter"] and row["planSource"] and type(floor) is int and number and flat.get("show_price", True)):
        return dict(row, reason="invalid")
    if not candidates:
        return dict(row, reason="no_object")
    matches = {
        (object_id, entrance)
        for object_id in candidates
        for entrance in entries.get((object_id, number, floor, area), ())
    }
    if len(matches) != 1:
        return dict(row, reason="ambiguous" if matches else "no_match")
    if not converted:
        return dict(row, reason="plan_conversion")
    object_id, entrance = matches.pop()
    return dict(row, object=object_id, entrance=entrance)


def identity(row):
    return row["object"], row["number"], row["floor"], row["entrance"]


def prepare(projects, flats, config, plans, base):
    objects = {row["id"]: row for row in config["objects"]}
    routes, entries = defaultdict(list), defaultdict(set)
    for object_id, house in objects.items():
        for building in house["buildings"]:
            routes[(house["project"], building)].append(object_id)
    with (ROOT / "declarations.csv").open(newline="") as stream:
        for record in csv.DictReader(stream):
            key = int(record["object_id"]), record["number"], int(record["floor"]), Decimal(record["area"])
            entries[key].add(record["entrance"])
    projects_by_id = {project["id"]: project for project in projects}
    flats_by_project = defaultdict(list)
    for flat in flats:
        if flat.get("type") in {"flat", "apartments"}:
            flats_by_project[flat["project"]].append(flat)
    outputs, viewer_projects = {}, []
    for project in config["projects"]:
        project_id = project["id"]
        live = projects_by_id.get(project_id, {})
        photos = sorted(live.get("slider_images") or [], key=lambda photo: photo.get("order") or 0)
        cover = next((photo["image"] for photo in photos if https(photo.get("image"))), "")
        thumbnail = f'covers/{project["key"]}.jpg'
        if (ROOT / thumbnail).is_file():
            cover = thumbnail
        project = dict(
            project, cover=cover, address=clean(live.get("address")),
            coords=live.get("coords") or "", project_class=clean(live.get("project_class")),
            completion_year=live.get("completion_year"), completion_quarter=live.get("completion_quarter"),
        )
        rows = [
            build_row(flat, entries, routes[(project_id, flat["building"])], plans)
            for flat in flats_by_project[project_id]
        ]
        counts = Counter(identity(row) for row in rows if "object" in row)
        groups = defaultdict(list)
        for row in rows:
            if "object" in row:
                if counts[identity(row)] > 1:
                    row["reason"] = "duplicate"
                else:
                    groups[row["object"]].append(row)
        counts = Counter(row.get("reason", row["status"]) for row in rows)
        filename = f'{project["key"]}.xml' if groups else None
        if filename:
            outputs[filename] = build_xml(project, dict(sorted(groups.items())), objects, base)
        viewer_projects.append(dict(project, file=filename, counts=counts, rows=rows,
                                    objects=[objects[object_id] for object_id in sorted(groups)]))
    return outputs, viewer_projects


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            pending.chmod(0o644)
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def build_catalog(flats_payload, projects_payload, *, plans_dir=None, seed=None, base=DEFAULT_IMAGE_BASE):
    base = image_base(base)
    projects = catalog_rows(projects_payload, "projects")
    flats = catalog_rows(flats_payload, "flats")
    if len({row["id"] for row in flats}) != len(flats):
        raise ValueError("Повторы лотов")
    config = json.loads((ROOT / "objects.json").read_text())
    configured = {project["id"] for project in config["projects"]}
    for flat in flats:
        project_id = flat["project"]
        if flat.get("type") not in {"flat", "apartments"} or project_id in configured:
            continue
        if type(project_id) is not int or project_id <= 0:
            raise ValueError("Некорректный ID проекта")
        config["projects"].append({
            "id": project_id, "key": f"project-{project_id}",
            "name": clean(flat.get("project_name")) or f"Проект {project_id}",
        })
        configured.add(project_id)
    urls = {row["plan"] for row in flats if row.get("type") in {"flat", "apartments"} and supported(row.get("plan"))}
    plans = prepare_plans(urls, plans_dir or ROOT / "plans", seed)
    outputs, view = prepare(projects, flats, config, plans, base)
    if not outputs:
        raise ValueError("Нет XML-фидов с подтвержденными лотами")
    source_updated = flats_payload.get("generated_at") if isinstance(flats_payload, dict) else None
    if source_updated and datetime.fromisoformat(source_updated).utcoffset() is None:
        raise ValueError("В дате выгрузки отсутствует часовой пояс")
    return {
        "generated": datetime.now(ZoneInfo("Europe/Moscow")).isoformat(timespec="seconds"),
        "source_updated": source_updated, "projects": view, "reasons": REASONS,
        "image_base": base, "plan_audit": {
            "total": len(plans),
            "passed": sum("file" in result for result in plans.values()),
            "files": [dict(result, source=url) for url, result in plans.items()],
        },
        "xml": {filename: xml.decode("utf-8") for filename, xml in outputs.items()},
    }


def encode_catalog(payload):
    return (CATALOG_PREFIX + json.dumps(payload, ensure_ascii=False) + ";\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flats", type=Path, help="Сохраненный ответ каталога квартир")
    parser.add_argument("--projects", type=Path, default=ROOT / "project-meta.json", help="Сведения о проектах")
    args = parser.parse_args()
    flats = json.loads(args.flats.read_text()) if args.flats else fetch(FLATS_URL)
    payload = build_catalog(
        flats, json.loads(args.projects.read_text()),
        base=image_base(os.environ.get("PUBLIC_BASE_URL", DEFAULT_IMAGE_BASE)),
    )
    outputs = payload["xml"]
    target = ROOT / "feeds"
    target.mkdir(exist_ok=True)
    for filename, content in outputs.items():
        atomic_write(target / filename, content.encode())
    atomic_write(ROOT / "catalog.js", encode_catalog(payload))
    atomic_write(ROOT / "plan-audit.json", json.dumps(payload["plan_audit"], ensure_ascii=False).encode())
    for project in payload["projects"]:
        if not project["file"]:
            (target / f'{project["key"]}.xml').unlink(missing_ok=True)
        print(project["name"], dict(project["counts"]))


if __name__ == "__main__":
    main()
