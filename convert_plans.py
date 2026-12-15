#!/usr/bin/env python3
"""Download flat SVG plans, convert them to JPG, and audit the rendered files."""

from __future__ import annotations

import argparse
import html
import json
import os
import math
import re
import shutil
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    import cairosvg
    from PIL import Image, ImageStat
except ImportError:
    cairosvg = None
    Image = ImageStat = None


FLATS_URL = "https://raw.githubusercontent.com/stasfactoryads-cloud/psk-official-data/main/api/flats.json"
USER_AGENT = "PSK-Feed-Generator/1.0"
MAX_SVG_BYTES = 20 * 1024 * 1024
TARGET_LONG_EDGE = 1200


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=45) as response:
        data = response.read(MAX_SVG_BYTES + 1)
    if len(data) > MAX_SVG_BYTES:
        raise ValueError("SVG превышает лимит 20 МБ")
    return data


def flat_rows(payload):
    rows = payload.get("flats", payload.get("results", [])) if isinstance(payload, dict) else payload
    return [row for row in rows if isinstance(row, dict)]


def is_free(flat):
    return str(flat.get("status", "")).strip().lower() in {"свободно", "available", "free"}


def audit_jpeg(path: Path) -> tuple[bool, str, tuple[int, int] | None]:
    if Image is None:
        identify = shutil.which("magick") or shutil.which("identify")
        if not identify:
            return False, "для аудита установите Pillow или ImageMagick", None
        try:
            if Path(identify).name == "magick":
                info = subprocess.run([identify, "identify", "-format", "%m %w %h %[standard-deviation]", str(path)], capture_output=True, text=True, check=True).stdout
            else:
                info = subprocess.run([identify, "-format", "%m %w %h %[standard-deviation]", str(path)], capture_output=True, text=True, check=True).stdout
            fmt, width, height, deviation = info.split()
            size = (int(width), int(height))
            if fmt != "JPEG":
                return False, f"формат {fmt}, ожидался JPEG", size
            if size[0] < 100 or size[1] < 100:
                return False, f"слишком маленький размер {size[0]}x{size[1]}", size
            if float(deviation) < 1.0:
                return False, "изображение почти пустое: нет заметных линий", size
            return True, "OK", size
        except Exception as exc:
            return False, f"не удалось проверить JPG через ImageMagick: {exc}", None
    try:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            image.load()
            if image.format != "JPEG":
                return False, f"формат {image.format}, ожидался JPEG", image.size
            if image.width < 100 or image.height < 100:
                return False, f"слишком маленький размер {image.width}x{image.height}", image.size
            rgb = image.convert("RGB")
            extrema = rgb.getextrema()
            if all(lo == hi for lo, hi in extrema):
                return False, "изображение полностью одноцветное", image.size
            # The marketplace preview must have a white canvas. Check small
            # patches in all four corners, not a single pixel, so a stray
            # antialiased edge cannot hide a black/transparent background.
            patch = max(4, min(image.width, image.height) // 80)
            corners = (
                (0, 0, patch, patch),
                (image.width - patch, 0, image.width, patch),
                (0, image.height - patch, patch, image.height),
                (image.width - patch, image.height - patch, image.width, image.height),
            )
            corner_means = [ImageStat.Stat(rgb.crop(box)).mean for box in corners]
            if any(min(mean) < 238 for mean in corner_means):
                return False, "фон по углам не белый", image.size
            # Reject a blank-looking render while allowing white architectural plans.
            gray = rgb.convert("L")
            stat = ImageStat.Stat(gray)
            if stat.stddev[0] < 1.0:
                return False, "изображение почти пустое: нет заметных линий", image.size
            return True, "OK", image.size
    except Exception as exc:
        return False, f"не удалось прочитать JPG: {exc}", None


def render_dimensions(svg_root, target_long_edge: int = TARGET_LONG_EDGE) -> tuple[int, int] | None:
    """Return an upscaled canvas size while preserving the source aspect ratio."""
    view_box = svg_root.get("viewBox") or svg_root.get("viewbox")
    source_width = source_height = None
    if view_box:
        try:
            _, _, source_width, source_height = [float(part) for part in re.split(r"[\s,]+", view_box.strip())]
        except (ValueError, TypeError):
            source_width = source_height = None
    if not source_width or not source_height:
        def dimension(name):
            raw = svg_root.get(name, "")
            match = re.match(r"^\s*([0-9]+(?:\.[0-9]*)?)", raw)
            return float(match.group(1)) if match else None
        source_width, source_height = dimension("width"), dimension("height")
    if not source_width or not source_height or source_width <= 0 or source_height <= 0:
        return None
    scale = max(1.0, target_long_edge / max(source_width, source_height))
    return max(1, math.ceil(source_width * scale)), max(1, math.ceil(source_height * scale))


def convert_svg(source_url: str, target: Path) -> tuple[bool, str, tuple[int, int] | None]:
    try:
        svg = fetch(source_url)
        root = ET.fromstring(svg)
        if root.tag.rsplit("}", 1)[-1].lower() != "svg":
            raise ValueError("корневой элемент документа не SVG")
        output_size = render_dimensions(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(".tmp.jpg")
        if cairosvg is not None and Image is not None:
            from io import BytesIO
            options = {}
            if output_size:
                options = {"output_width": output_size[0], "output_height": output_size[1]}
            # Keep CairoSVG from loading external resources embedded in the SVG.
            png = cairosvg.svg2png(bytestring=svg, unsafe=False, **options)
            with Image.open(BytesIO(png)) as image:
                # CairoSVG preserves SVG transparency. RGB conversion alone
                # turns transparent pixels black, so flatten explicitly onto
                # an opaque white canvas before writing JPEG.
                rgba = image.convert("RGBA")
                white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                white.alpha_composite(rgba)
                white.convert("RGB").save(temp, "JPEG", quality=92, optimize=True)
        else:
            renderer = shutil.which("rsvg-convert")
            converter = shutil.which("magick") or shutil.which("convert")
            if not renderer or not converter:
                raise RuntimeError("нужны CairoSVG и Pillow либо программы rsvg-convert и ImageMagick")
            png_path = target.with_suffix(".tmp.png")
            try:
                command = [renderer, "--format", "png", "--output", str(png_path)]
                if output_size:
                    command.extend(["--width", str(output_size[0]), "--height", str(output_size[1]), "--keep-aspect-ratio"])
                subprocess.run(command, input=svg, check=True, capture_output=True)
                if Path(converter).name == "magick":
                    command = [converter, str(png_path), "-background", "white", "-alpha", "remove", "-quality", "92", str(temp)]
                else:
                    command = [converter, str(png_path), "-background", "white", "-alpha", "remove", "-quality", "92", str(temp)]
                subprocess.run(command, check=True, capture_output=True)
            finally:
                png_path.unlink(missing_ok=True)
        ok, message, size = audit_jpeg(temp)
        if ok:
            temp.replace(target)
            return True, message, size
        temp.unlink(missing_ok=True)
        return False, message, size
    except Exception as exc:
        return False, f"ошибка преобразования: {exc}", None


def write_report(rows: list[dict], report_path: Path) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    cards = []
    for row in rows:
        preview = f'<img src="{html.escape(row["preview_path"])}" alt="Планировка {html.escape(row["label"])}">' if row["ok"] else ""
        size = f'{row["size"][0]} × {row["size"][1]}' if row["size"] else "размер не определен"
        cards.append(
            f'<article class="{"ok" if row["ok"] else "fail"}"><h2>{html.escape(row["label"])}</h2>'
            f'<p>{"УСПЕШНО" if row["ok"] else "ОШИБКА"}: {html.escape(row["message"])} · {size}</p>'
            f'{preview}<small>{html.escape(row["source"])}<br>{html.escape(row["relative_path"])}</small></article>'
        )
    passed = sum(row["ok"] for row in rows)
    report_path.write_text(
        '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        '<title>Аудит JPG-планировок</title><style>body{font:15px Arial,sans-serif;margin:24px;background:#f4f4f4;color:#222}'
        'h1{font-size:24px}main{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:16px}'
        'article{background:white;padding:16px;border:2px solid #aaa}.ok{border-color:#27824b}.fail{border-color:#bd3030}'
        'img{width:100%;height:260px;object-fit:contain;background:#eee}small{display:block;overflow-wrap:anywhere;color:#555;margin-top:12px}</style>'
        f'<h1>Аудит конвертации: {passed}/{len(rows)} успешно</h1><main>{"".join(cards)}</main></html>',
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Конвертация и визуальный аудит планировок SVG → JPG")
    parser.add_argument("--flats-url", default=FLATS_URL)
    parser.add_argument("--output", type=Path, default=Path("public/images/plans"))
    parser.add_argument("--report", type=Path, default=Path("public/plan-audit.html"))
    parser.add_argument("--all-statuses", action="store_true", help="обрабатывать также не свободные квартиры")
    args = parser.parse_args()
    try:
        payload = json.loads(fetch(args.flats_url).decode("utf-8"))
    except Exception as exc:
        print(f"Не удалось загрузить каталог квартир: {exc}", file=sys.stderr)
        return 2

    rows = []
    seen = set()
    for flat in flat_rows(payload):
        if not args.all_statuses and not is_free(flat):
            continue
        flat_id = str(flat.get("id", "unknown"))
        for field, suffix in (("plan", "plan"), ("floor_plan", "floor")):
            source = flat.get(field)
            if not isinstance(source, str) or not source.startswith("https://"):
                continue
            key = (flat_id, suffix, source)
            if key in seen:
                continue
            seen.add(key)
            target = args.output / f"{flat_id}_{suffix}.jpg"
            ok, message, size = convert_svg(source, target)
            rows.append({"label": f"лот {flat_id}, {suffix}", "source": source, "relative_path": target.name, "preview_path": os.path.relpath(target.resolve(), args.report.parent.resolve()), "ok": ok, "message": message, "size": size})
            print(f'{"OK" if ok else "FAIL"} {target}: {message}' + (f" ({size[0]}x{size[1]})" if size else ""))

    write_report(rows, args.report)
    total_ok = sum(row["ok"] for row in rows)
    print(f"Аудит: {total_ok}/{len(rows)} успешно. HTML-отчет: {args.report}")
    if not rows:
        print("Не найдено SVG-планировок для обработки", file=sys.stderr)
        return 1
    return 0 if total_ok == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
