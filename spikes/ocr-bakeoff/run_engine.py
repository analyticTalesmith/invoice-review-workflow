"""Run one OCR engine over a list of page images and write its lines as JSON.

Standalone on purpose: each engine runs in its own virtual environment, so this script
imports nothing from the project. Usage:

    python run_engine.py <engine> <sample.txt> <output_dir>

Writes ``<output_dir>/<engine>/<page>.json`` with ``lines`` (text, axis-aligned bbox in
image pixels, confidence) and ``seconds``, plus ``_run.json`` with load time and versions.
"""

from __future__ import annotations

import json
import sys
import time
from importlib.metadata import version
from pathlib import Path
from typing import Any

Line = dict[str, Any]


def _box(points: Any) -> list[int]:
    xs = [float(point[0]) for point in points]
    ys = [float(point[1]) for point in points]
    return [int(min(xs)), int(min(ys)), int(max(xs) + 0.999), int(max(ys) + 0.999)]


def rapidocr_engine() -> tuple[Any, dict[str, str]]:
    from rapidocr import RapidOCR

    engine = RapidOCR()

    def read(path: Path) -> list[Line]:
        result = engine(str(path))
        if result is None or result.boxes is None:
            return []
        return [
            {"text": str(text), "bbox": _box(box), "confidence": float(score)}
            for box, text, score in zip(result.boxes, result.txts, result.scores, strict=True)
        ]

    return read, {"rapidocr": version("rapidocr"), "onnxruntime": version("onnxruntime")}


def paddle_engine() -> tuple[Any, dict[str, str]]:
    from paddleocr import PaddleOCR

    engine = PaddleOCR(
        lang="en",
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        enable_mkldnn=False,  # oneDNN path crashes on Windows CPU (PIR attribute bug)
    )

    def read(path: Path) -> list[Line]:
        lines: list[Line] = []
        for page in engine.predict(str(path)):
            for poly, text, score in zip(
                page["rec_polys"], page["rec_texts"], page["rec_scores"], strict=True
            ):
                lines.append({"text": str(text), "bbox": _box(poly), "confidence": float(score)})
        return lines

    return read, {"paddleocr": version("paddleocr"), "paddlepaddle": version("paddlepaddle")}


def doctr_engine() -> tuple[Any, dict[str, str]]:
    from doctr.io import DocumentFile
    from doctr.models import ocr_predictor

    engine = ocr_predictor(pretrained=True)

    def read(path: Path) -> list[Line]:
        document = engine(DocumentFile.from_images([str(path)]))
        page = document.pages[0]
        width, height = page.dimensions[1], page.dimensions[0]
        lines: list[Line] = []
        for block in page.blocks:
            for line in block.lines:
                (x0, y0), (x1, y1) = line.geometry
                lines.append(
                    {
                        "text": " ".join(word.value for word in line.words),
                        "bbox": [
                            int(x0 * width),
                            int(y0 * height),
                            int(x1 * width + 0.999),
                            int(y1 * height + 0.999),
                        ],
                        "confidence": min(word.confidence for word in line.words),
                    }
                )
        return lines

    return read, {"python-doctr": version("python-doctr"), "torch": version("torch")}


ENGINES = {"rapidocr": rapidocr_engine, "paddleocr": paddle_engine, "doctr": doctr_engine}


def main(engine_name: str, sample_file: str, output_dir: str) -> None:
    pages = [Path(line) for line in Path(sample_file).read_text().splitlines() if line]
    output = Path(output_dir) / engine_name
    output.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    read, versions = ENGINES[engine_name]()
    load_seconds = time.perf_counter() - started
    for page in pages:
        started = time.perf_counter()
        lines = read(page)
        seconds = time.perf_counter() - started
        (output / f"{page.stem}.json").write_text(
            json.dumps({"lines": lines, "seconds": seconds}), encoding="utf-8"
        )
    (output / "_run.json").write_text(
        json.dumps({"load_seconds": load_seconds, "pages": len(pages), "versions": versions}),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main(*sys.argv[1:4])
