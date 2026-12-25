"""Fast input checks. No browser process or private project files are needed."""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "examples")]
import demo
import details
import diverging
import equation
import highlight
import outline
import regions
import reveal
import switch


class InputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name)
        demo.make_jobs(cls.root)

    def job(self, name):
        return json.loads((self.root / f"{name}.json").read_text(encoding="utf-8"))

    def test_pdf_requires_unambiguous_evidence(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            for y in (100, 200):
                page.insert_text((100, y), "Print 20 copies")
            with self.assertRaisesRegex(ValueError, "occurrence"):
                highlight.locate(page, {"text": "20"}, 1, (595, 842))
            box, focus = highlight.locate(
                page,
                {"text": "Print 20 copies", "occurrence": 2, "focus": "20"},
                1,
                (595, 842),
            )[0]
            self.assertGreater(box[1], 150)
            self.assertLess(focus[2] - focus[0], box[2] - box[0])

    def test_result_and_units(self):
        job = self.job("equation")
        self.assertEqual(equation.plan(job)["terms"][-1]["total"], "48")
        job["expect"]["value"] = 47
        with self.assertRaisesRegex(ValueError, "实际为"):
            equation.plan(job)
        job["terms"][1]["unit"] = "秒"
        with self.assertRaisesRegex(ValueError, "单位"):
            equation.plan(job)

    def test_outline_stays_on_image(self):
        with self.assertRaisesRegex(ValueError, "超出"):
            outline.contour({"box": [100, 100, 1080, 300]}, 960, 540, 1)

    def test_sample_circle_does_not_invent_missing_pixels(self):
        job = self.job("details")
        job["targets"][0]["circle"] = [10, 10, 20]
        with self.assertRaisesRegex(ValueError, "取样超出"):
            details.plan(job, (1280, 720))

    def test_switch_needs_two_objects(self):
        job = self.job("switch")
        job["groups"][1]["name"] = job["groups"][0]["name"]
        with self.assertRaisesRegex(ValueError, "两个不同主体"):
            switch.prepare(job, self.root, self.root)

    def test_overlapping_regions(self):
        job = self.job("regions")
        job["zones"][1]["rect"] = job["zones"][0]["rect"]
        with self.assertRaisesRegex(ValueError, "重叠"):
            regions.Scene(job, self.root)

    def test_true_zero_and_mean(self):
        job = self.job("diverging")
        chart = diverging.Chart(job, self.root)
        self.assertEqual(chart.avg, 8)
        self.assertEqual(chart.bars[3]["y"], chart.zero)
        job["mean"]["value"] = 9
        with self.assertRaisesRegex(ValueError, "均值"):
            diverging.Chart(job, self.root)

    def test_positive_counts_do_not_imply_losses(self):
        job = self.job("diverging")
        for row in job["rows"]:
            row["value"] = abs(row["value"])
        with self.assertRaisesRegex(ValueError, "正负两组"):
            diverging.Chart(job, self.root)

    def test_reveal_needs_transparency(self):
        job = self.job("reveal")
        job["person"] = "desk.png"
        path = self.root / "opaque.json"
        path.write_text(json.dumps(job), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Alpha|透明背景"):
            reveal.plan(path)


if __name__ == "__main__":
    unittest.main()
