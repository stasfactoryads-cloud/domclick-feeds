#!/usr/bin/env python3
"""Convert PSK SVG floor plans to audited, content-addressed JPEGs."""

import argparse
import hashlib
import io
import json
import math
import os
import re
import subprocess
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import cairosvg
from PIL import Image, ImageChops, ImageStat


MAX_SVG_BYTES = 20 * 1024 * 1024
LONG_EDGE = 1400
WORKERS = 8
PLAN_NAME = re.compile(r"[0-9a-f]{40}\.jpg")
HOST = "storage.yandexcloud.net"
SVG10_DTD = re.compile(
    rb'<!DOCTYPE\s+svg\s+PUBLIC\s+"-//W3C//DTD SVG 1\.0//EN"\s+'
    rb'"https?://www\.w3\.org/TR/2001/REC-SVG-20010904/DTD/svg10\.dtd"\s*>'
)


def supported(url):
    if not isinstance(url, str):
        return False
    source = urlsplit(url)
    return (source.scheme == "https" and source.netloc == HOST
            and source.path.startswith("/psk-media/media/") and source.path.lower().endswith(".svg"))


def filename(url):
    return hashlib.sha256(f"rsvg-white-{LONG_EDGE}-v1:{url}".encode()).hexdigest()[:40] + ".jpg"


def local_path(paths, name):
    return next((directory / name for directory in paths if (directory / name).is_file()), None)


def fetch(url):
    if not supported(url):
        raise ValueError("Ожидалась HTTPS-ссылка на SVG в хранилище ПСК")
    request = urllib.request.Request(url, headers={"User-Agent": "PSK-DomRF-Feed/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        if not supported(response.geturl()):
            raise ValueError("Недопустимый адрес после перенаправления")
        data = response.read(MAX_SVG_BYTES + 1)
    if len(data) > MAX_SVG_BYTES:
        raise ValueError("SVG превышает 20 МБ")
    return data


def dimensions(svg):
    if re.search(rb"<!DOCTYPE|<!ENTITY", svg, re.I):
        raise ValueError("SVG содержит объявление DTD")
    root = ET.fromstring(svg)
    if root.tag not in {"svg", "{http://www.w3.org/2000/svg}svg"}:
        raise ValueError("Файл не является SVG")
    dimension = r"([0-9]+(?:\.[0-9]+)?)(?:px)?"
    fixed = [re.fullmatch(dimension, root.get(key, "").strip()) for key in ("width", "height")]
    if all(fixed):
        width, height = (float(match[1]) for match in fixed)
    else:
        _, _, width, height = map(float, re.split(r"[\s,]+", root.get("viewBox", "").strip()))
    if not (math.isfinite(width) and math.isfinite(height) and width > 0 and height > 0):
        raise ValueError("Некорректный размер SVG")
    return width, height


def audit_jpeg(path, expected=None, reference=None):
    if path.stat().st_size > 5 * 1024 * 1024:
        raise ValueError("JPG превышает 5 МБ")
    with Image.open(path) as image:
        if image.format != "JPEG" or image.mode != "RGB":
            raise ValueError("Ожидался файл JPEG в RGB")
        image.verify()
    with Image.open(path) as image:
        width, height = image.size
        if not (min(width, height) >= 100 and LONG_EDGE - 1 <= max(width, height) <= LONG_EDGE + 1):
            raise ValueError(f"Недопустимый размер JPG {width}×{height}")
        image.load()
        if ImageStat.Stat(image.convert("L")).stddev[0] < 2:
            raise ValueError("Почти пустая планировка")
        if expected:
            scale = LONG_EDGE / max(expected)
            if max(abs(width - expected[0] * scale), abs(height - expected[1] * scale)) > 2:
                raise ValueError("Пропорции JPG отличаются от SVG")
        if reference and max(ImageStat.Stat(ImageChops.difference(image, reference)).mean) > 5:
            raise ValueError("Заметные потери деталей при сохранении JPG")
        return width, height


def convert(svg, target):
    svg = SVG10_DTD.sub(b"", svg, count=1)
    expected = dimensions(svg)
    scale = LONG_EDGE / max(expected)
    width, height = (max(1, round(length * scale)) for length in expected)
    try:
        png = subprocess.run(
            ["rsvg-convert", "--width", str(width), "--height", str(height),
             "--background-color", "white"],
            input=svg, capture_output=True, check=True, timeout=25,
        ).stdout
    except subprocess.CalledProcessError:
        # Some Adobe Illustrator patterns fail in librsvg but render in CairoSVG.
        png = cairosvg.svg2png(bytestring=svg, output_width=width, output_height=height,
                               background_color="white", unsafe=False)
    with Image.open(io.BytesIO(png)) as image:
        reference = image.convert("RGB")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".jpg", delete=False) as stream:
        pending = Path(stream.name)
        try:
            reference.save(stream, "JPEG", quality=91, optimize=True, subsampling=0)
            stream.close()
            size = audit_jpeg(pending, expected, reference)
            pending.chmod(0o644)
            pending.replace(target)
            return size
        finally:
            pending.unlink(missing_ok=True)


def prepare_plans(urls, output, seed=None):
    inputs = sorted(set(urls))
    paths = (output, seed) if seed and seed != output else (output,)

    def prepare(url):
        name = filename(url)
        for directory in paths:
            candidate = directory / name
            try:
                width, height = audit_jpeg(candidate)
                return url, {"file": name, "width": width, "height": height}
            except (OSError, ValueError):
                continue
        for attempt in range(3):
            try:
                svg = fetch(url)
                break
            except ValueError as error:
                return url, {"error": str(error)}
            except OSError as error:
                if attempt == 2:
                    return url, {"error": str(error)}
        try:
            width, height = convert(svg, output / name)
            return url, {"file": name, "width": width, "height": height}
        except (OSError, ValueError, ET.ParseError, subprocess.TimeoutExpired) as error:
            return url, {"error": str(error)}

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return dict(pool.map(prepare, inputs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="Путь к SVG или HTTPS-ссылка на планировку ПСК")
    parser.add_argument("destination", type=Path, help="Путь к выходному JPG")
    args = parser.parse_args()
    svg = fetch(args.source) if args.source.startswith("https://") else Path(args.source).read_bytes()
    if len(svg) > MAX_SVG_BYTES:
        parser.error("SVG превышает 20 МБ")
    width, height = convert(svg, args.destination)
    print(f"{args.destination}: JPEG {width}×{height}, проверка пройдена")


if __name__ == "__main__":
    main()
