import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image

from generate import ROOT, build_catalog
from plans import LONG_EDGE, audit_jpeg, convert


class PlanConversionTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name) / "plan.jpg"

    def test_transparency_detail_and_proportions(self):
        source = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">
            <rect x="30" y="30" width="340" height="140" stroke="black" stroke-width="8" fill="none"/>
            <rect x="50" y="50" width="80" height="80" fill="#c62a2d"/>
        </svg>"""
        self.assertEqual(convert(source, self.output), (LONG_EDGE, LONG_EDGE // 2))
        with Image.open(self.output) as jpg:
            self.assertEqual(jpg.getpixel((0, 0)), (255, 255, 255))
            self.assertLess(max(jpg.getpixel((105, 350))), 30)
            self.assertGreater(jpg.getpixel((225, 225))[0], 175)

    def test_blank_svg_is_rejected_without_overwriting_valid_jpeg(self):
        valid = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
            <circle cx="50" cy="50" r="20" fill="black"/>
        </svg>'''
        blank = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"/>'
        convert(valid, self.output)
        original = self.output.read_bytes()
        with self.assertRaisesRegex(ValueError, "Почти пустая"):
            convert(blank, self.output)
        self.assertEqual(self.output.read_bytes(), original)

    def test_rejects_non_svg_and_truncated_jpeg(self):
        with self.assertRaises(ValueError):
            convert(b"<html/>", self.output)
        source = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
            <circle cx="50" cy="50" r="20"/>
        </svg>'''
        convert(source, self.output)
        self.output.write_bytes(self.output.read_bytes()[:512])
        with self.assertRaises(OSError):
            audit_jpeg(self.output)


class FeedPlanTest(unittest.TestCase):
    def test_only_audited_jpeg_enters_feed(self):
        domain = "https://storage.yandexcloud.net/psk-media/media/"
        urls = [domain + "passed.svg", domain + "failed.svg"]
        base = "https://feeds.example.ru"
        filename = "a" * 40 + ".jpg"
        objects = json.loads((ROOT / "objects.json").read_text())["objects"]
        house = next(row for row in objects if row["project"] == 45)
        with (ROOT / "declarations.csv").open(newline="") as stream:
            matches = [row for row in csv.DictReader(stream) if int(row["object_id"]) == house["id"]][:2]
        flats = [
            {"id": idx, "building": house["buildings"][0], "type": "flat", "project": house["project"],
             "number": row["number"], "floor": int(row["floor"]), "area": row["area"],
             "status": "Свободно", "price": 10000000, "plan": url}
            for idx, (row, url) in enumerate(zip(matches, urls), 1)
        ]
        outcomes = {urls[0]: {"file": filename, "width": 1400, "height": 1400},
                    urls[1]: {"error": "Почти пустая планировка"}}
        with patch("generate.prepare_plans", return_value=outcomes):
            catalog = build_catalog(flats, [{"id": house["project"]}], base=base)
        project = next(project for project in catalog["projects"] if project["id"] == house["project"])
        self.assertEqual(project["counts"], {"free": 1, "plan_conversion": 1})
        xml = ET.fromstring(catalog["xml"][project["file"]])
        self.assertEqual([image.text for image in xml.findall(".//image")], [f"{base}/plans/{filename}"])
        self.assertEqual(project["rows"][0]["planSource"], urls[0])


if __name__ == "__main__":
    unittest.main()
