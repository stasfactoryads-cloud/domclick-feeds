#!/usr/bin/env python3
"""Serve the PSK viewer and refresh its XML feeds in the background."""

import io
import json
import logging
import os
import re
import threading
from datetime import datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from generate import (
    CATALOG_PREFIX, DEFAULT_IMAGE_BASE, FLATS_URL, ROOT, atomic_write, build_catalog,
    encode_catalog, fetch, image_base,
)
from plans import PLAN_NAME, local_path


LOG = logging.getLogger("psk-feeds")
STATIC_PATHS = {"/", "/index.html", "/viewer.css", "/viewer.js", "/audit.html", "/audit.js"}
ASSET_PATH = re.compile(r"/(?:covers/[a-z0-9-]+\.jpg|brand/[a-z0-9-]+\.(?:woff|svg))")
FEED_PATH = re.compile(r"/feeds/([a-z0-9-]+\.xml)")


class Catalog:
    def __init__(self, path, base):
        self.path = path
        self.base = image_base(base)
        self.plans = path.parent / "plans"
        self.plan_paths = (self.plans, ROOT / "plans")
        self.last_error = False
        snapshots = []
        for candidate in (path, ROOT / "catalog.js"):
            try:
                raw = candidate.read_bytes()
                text = raw.decode()
                if not text.startswith(CATALOG_PREFIX):
                    raise ValueError("Неизвестный формат каталога")
                payload = json.loads(text[len(CATALOG_PREFIX):].strip().removesuffix(";"))
                snapshot = self.compile(payload)
                datetime.fromisoformat(snapshot[2] or snapshot[3])
                datetime.fromisoformat(snapshot[3])
                snapshots.append(snapshot)
            except FileNotFoundError:
                continue
            except (ValueError, KeyError, TypeError, AttributeError):
                LOG.warning("Невозможно прочитать снимок %s", candidate)
        self.snapshot = max(snapshots, key=lambda item: (
            datetime.fromisoformat(item[2] or item[3]), datetime.fromisoformat(item[3]),
        ), default=None)
        self.projects = json.loads((ROOT / "project-meta.json").read_text())

    def compile(self, payload):
        if not payload["xml"]:
            raise ValueError("Пустой набор фидов")
        audit = payload["plan_audit"]
        for entry in audit["files"]:
            name = entry.get("file")
            if name and (not PLAN_NAME.fullmatch(name) or not local_path(self.plan_paths, name)):
                raise ValueError(f"Отсутствует планировка {name}")
        old_base = image_base(payload["image_base"])
        if old_base != self.base:
            xml = {name: content.replace(f"{old_base}/plans/", f"{self.base}/plans/")
                   for name, content in payload["xml"].items()}
            payload = dict(payload, image_base=self.base, xml=xml)
        files = {name: content.encode() for name, content in payload["xml"].items()}
        return encode_catalog(payload), files, payload.get("source_updated"), payload["generated"], audit

    def refresh(self):
        data = fetch(FLATS_URL)
        incoming_date = data.get("generated_at")
        previous = self.snapshot
        cached_date = previous[2] if previous else None
        if cached_date and (
            not incoming_date or datetime.fromisoformat(incoming_date) < datetime.fromisoformat(cached_date)
        ):
            raise ValueError("Источник вернул более старую выгрузку")
        if cached_date and incoming_date == cached_date and previous[4]["passed"] == previous[4]["total"]:
            return
        payload = build_catalog(data, self.projects, plans_dir=self.plans, seed=ROOT / "plans", base=self.base)
        snapshot = self.compile(payload)
        atomic_write(self.path, snapshot[0])
        self.snapshot = snapshot
        LOG.info("Каталог обновлен, XML-фидов: %d, JPG: %d/%d",
                 len(snapshot[1]), snapshot[4]["passed"], snapshot[4]["total"])

    def run(self, interval, retry):
        wake = threading.Event()
        while True:
            try:
                self.refresh()
                self.last_error = False
                audit = self.snapshot[4]
                delay = retry if audit["passed"] < audit["total"] else interval
            except (OSError, ValueError, KeyError, TypeError) as error:
                self.last_error = True
                LOG.warning("Сохранен последний каталог, обновление повторится: %s", error)
                delay = retry
            wake.wait(delay)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def send_head(self):
        path = self.path.partition("?")[0]
        if path in STATIC_PATHS or ASSET_PATH.fullmatch(path):
            return super().send_head()

        catalog = self.server.catalog
        snapshot = catalog.snapshot
        if path == "/healthz":
            metadata = {
                "status": "ok" if snapshot else "initializing",
                "feeds": len(snapshot[1]) if snapshot else 0,
                "source_updated": snapshot[2] if snapshot else None,
                "generated": snapshot[3] if snapshot else None,
                "plans": snapshot[4]["passed"] if snapshot else 0,
                "refresh_failed": catalog.last_error,
            }
            status = HTTPStatus.OK if snapshot else HTTPStatus.SERVICE_UNAVAILABLE
            return self.send_data(json.dumps(metadata).encode(), "application/json", status)
        if path.startswith("/plans/"):
            name = path.removeprefix("/plans/")
            image = local_path(catalog.plan_paths, name) if PLAN_NAME.fullmatch(name) else None
            if image:
                with image.open("rb") as stream:
                    return self.send_data(stream.read(), "image/jpeg")
            self.send_error(HTTPStatus.NOT_FOUND)
            return None
        if not snapshot:
            self.send_error(HTTPStatus.SERVICE_UNAVAILABLE, "Catalog is initializing")
            return None
        javascript, files, _, _, audit = snapshot
        if path == "/catalog.js":
            return self.send_data(javascript, "text/javascript; charset=utf-8")
        if path == "/plan-audit.json":
            return self.send_data(json.dumps(audit, ensure_ascii=False).encode(), "application/json; charset=utf-8")
        match = FEED_PATH.fullmatch(path)
        if match and match[1] in files:
            return self.send_data(files[match[1]], "application/xml; charset=utf-8")
        self.send_error(HTTPStatus.NOT_FOUND)
        return None

    def send_data(self, content, content_type, status=HTTPStatus.OK):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        return io.BytesIO(content)

    def list_directory(self, path):
        self.send_error(HTTPStatus.NOT_FOUND)
        return None


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    data_dir = Path(os.environ.get("DATA_DIR", ROOT / ".runtime"))
    data_dir.mkdir(parents=True, exist_ok=True)
    catalog = Catalog(data_dir / "catalog.js", os.environ.get("PUBLIC_BASE_URL", DEFAULT_IMAGE_BASE))
    interval = int(os.environ.get("REFRESH_SECONDS", "3600"))
    retry = int(os.environ.get("RETRY_SECONDS", "300"))
    if min(interval, retry) <= 0:
        raise ValueError("Интервалы обновления должны быть положительными")
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    with ThreadingHTTPServer((host, port), Handler) as server:
        server.catalog = catalog
        threading.Thread(target=catalog.run, args=(interval, retry), daemon=True).start()
        LOG.info("Каталог доступен на http://%s:%d", host, port)
        server.serve_forever()


if __name__ == "__main__":
    main()
