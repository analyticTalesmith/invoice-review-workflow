"""Enlarged region reads (ADR 0014): the crop is enlarged for the reader, and OCR's boxes
come back in the page's own coordinates."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from invoice_processing.extraction import OcrLine
from invoice_processing.regions import SCALE, LocalRegionReader
from invoice_processing.vision import VisionFields


class SeeingReader:
    """Records the size of each image it is given; answers with one fixed line."""

    def __init__(self) -> None:
        self.sizes: list[tuple[int, int]] = []

    def read(self, image_path: Path) -> list[OcrLine]:
        with Image.open(image_path) as image:
            self.sizes.append(image.size)
        return [OcrLine("Total $263.00", 1, (20, 10, 220, 50), 0.9)]


class SeeingVision:
    def __init__(self) -> None:
        self.sizes: list[tuple[int, int]] = []

    def read(self, image_path: Path) -> VisionFields:
        with Image.open(image_path) as image:
            self.sizes.append(image.size)
        return VisionFields(total=263.0)


def page(tmp_path: Path) -> Path:
    path = tmp_path / "page.png"
    Image.new("RGB", (800, 1000), "white").save(path)
    return path


def test_a_region_is_read_enlarged_and_mapped_back_to_the_page(tmp_path: Path) -> None:
    ocr = SeeingReader()
    reader = LocalRegionReader(ocr, SeeingVision())
    lines = reader.ocr(page(tmp_path), (0, 100, 600, 140))
    assert ocr.sizes == [(600 * SCALE, 40 * SCALE)]
    assert lines == [OcrLine("Total $263.00", 1, (10, 105, 110, 125), 0.9)]


def test_a_box_past_the_edge_is_clipped_to_the_page(tmp_path: Path) -> None:
    ocr = SeeingReader()
    LocalRegionReader(ocr, SeeingVision()).ocr(page(tmp_path), (0, 900, 900, 1100))
    assert ocr.sizes == [(800 * SCALE, 100 * SCALE)]


def test_the_whole_page_is_read_enlarged_when_no_region_is_given(tmp_path: Path) -> None:
    vision = SeeingVision()
    read = LocalRegionReader(SeeingReader(), vision).vision(page(tmp_path), None)
    assert vision.sizes == [(800 * SCALE, 1000 * SCALE)]
    assert read.total == 263.0
