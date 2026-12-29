"""Read one region of a page enlarged, for the recovery step (ADR 0014).

The crop is scaled up so each character has more pixels: the vision model resizes a whole
page to its own budget, and small print loses detail there. OCR's boxes are mapped back to
the page's own coordinates, so the re-read lines take the place of the originals.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from math import ceil, floor
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

from PIL import Image

from invoice_processing.extraction import OcrLine
from invoice_processing.vision import VisionFields

SCALE = 2

Box = tuple[int, int, int, int]


class OcrPageReader(Protocol):
    def read(self, image_path: Path) -> list[OcrLine]: ...


class VisionPageReader(Protocol):
    def read(self, image_path: Path) -> VisionFields: ...


@contextmanager
def _enlarged(page: Path, box: Box | None) -> Generator[tuple[Path, Box]]:
    """The region, clipped to the page and enlarged, as a temporary PNG, with the clipped
    box it came from."""
    with Image.open(page) as image, TemporaryDirectory() as folder:
        width, height = image.size
        x0, y0, x1, y1 = box if box is not None else (0, 0, width, height)
        clipped = (max(0, x0), max(0, y0), min(width, x1), min(height, y1))
        crop = image.crop(clipped)
        crop = crop.resize((crop.width * SCALE, crop.height * SCALE), Image.Resampling.LANCZOS)
        path = Path(folder) / "region.png"
        crop.save(path)
        yield path, clipped


class LocalRegionReader:
    """Region reads with this machine's OCR and vision readers."""

    def __init__(self, ocr: OcrPageReader, vision: VisionPageReader) -> None:
        self._ocr = ocr
        self._vision = vision

    def ocr(self, page: Path, box: Box | None) -> list[OcrLine]:
        with _enlarged(page, box) as (path, (left, top, _, _)):
            lines = self._ocr.read(path)
        return [
            OcrLine(
                text=line.text,
                page=line.page,
                bbox=(
                    left + floor(line.bbox[0] / SCALE),
                    top + floor(line.bbox[1] / SCALE),
                    left + ceil(line.bbox[2] / SCALE),
                    top + ceil(line.bbox[3] / SCALE),
                ),
                confidence=line.confidence,
            )
            for line in lines
        ]

    def vision(self, page: Path, box: Box | None) -> VisionFields:
        with _enlarged(page, box) as (path, _):
            return self._vision.read(path)
