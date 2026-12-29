"""Local RapidOCR adapter using the CPU ONNX Runtime package."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from math import ceil, floor
from pathlib import Path
from typing import Any

from PIL import Image

from invoice_processing.extraction import OcrLine


class OcrUnavailable(RuntimeError):
    """Raised when RapidOCR or its local inference runtime is unavailable."""


@dataclass
class RapidOcrReader:
    """Convert RapidOCR line results into the project's reader interface."""

    _engine: Any | None = field(default=None, init=False, repr=False)

    def read(self, image_path: Path) -> list[OcrLine]:
        engine = self._get_engine()
        with Image.open(image_path) as image:
            width, height = image.size
        result = engine(str(image_path))
        if result is None or result.boxes is None:
            return []

        lines: list[OcrLine] = []
        for polygon, raw_text, raw_confidence in zip(
            result.boxes, result.txts, result.scores, strict=True
        ):
            text = str(raw_text).strip()
            if not text:
                continue
            x0 = floor(min(float(point[0]) for point in polygon))
            y0 = floor(min(float(point[1]) for point in polygon))
            x1 = ceil(max(float(point[0]) for point in polygon))
            y1 = ceil(max(float(point[1]) for point in polygon))
            if x0 < 0 or y0 < 0 or x1 > width or y1 > height or x0 >= x1 or y0 >= y1:
                continue
            lines.append(
                OcrLine(
                    text=text,
                    page=1,
                    bbox=(x0, y0, x1, y1),
                    confidence=float(raw_confidence),
                )
            )
        return lines

    def _get_engine(self) -> Any:
        if self._engine is None:
            try:
                from rapidocr import RapidOCR

                self._engine = RapidOCR()
            except ImportError as error:
                raise OcrUnavailable(
                    "RapidOCR and ONNX Runtime are missing from this Python environment. "
                    "Install the locked project dependencies; this pilot has no hosted fallback."
                ) from error
        return self._engine

    @staticmethod
    def versions() -> dict[str, str]:
        """Return the OCR package versions included in a pilot report."""
        try:
            return {
                "engine": f"RapidOCR {version('rapidocr')}",
                "runtime": f"ONNX Runtime {version('onnxruntime')}",
            }
        except PackageNotFoundError as error:
            raise OcrUnavailable(
                "RapidOCR and ONNX Runtime must be installed to evaluate the pilot."
            ) from error
