"""Vision-model reading through Instructor: money parsing, scoring, and the request shape."""

import base64
from pathlib import Path
from typing import Any

import pytest

from invoice_processing.vision import (
    VisionFields,
    VisionReader,
    dollars_to_cents,
    money_to_cents,
    ollama_base_url,
    score_fields,
)


@pytest.mark.parametrize(
    ("printed", "cents"),
    [
        ("$1,234.56", 123456),
        ("USD 1,234.56", 123456),
        ("1,234.56", 123456),
        ("-$1,871.23", -187123),
        ("-1,871.23", -187123),
        ("222.44-", -22244),
        ("($84.85)", -8485),
        ("$0.00", 0),
        (None, None),
        ("", None),
        ("see attached", None),
    ],
)
def test_money_to_cents_reads_printed_amounts(printed: str | None, cents: int | None) -> None:
    assert money_to_cents(printed) == cents


def _printed(**overrides: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "vendor_name": "Ninefold IT Support",
        "vendor_tax_id": "00-5488175",
        "invoice_number": "NF01114",
        "issue_date": "2026-01-21",
        "due_date": "2026-02-20",
        "subtotal_cents": 178638,
        "total_cents": 187123,
    }
    return fields | overrides


def test_score_fields_compares_each_key_field_with_what_was_printed() -> None:
    read = VisionFields(
        vendor_name="Ninefold  IT Support",
        vendor_tax_id="00-5488175",
        invoice_number="NFO1114",
        issue_date="2026-01-21",
        due_date="2026-02-21",
        subtotal=1786.38,
        total=1871.23,
    )
    assert score_fields(read, _printed()) == {
        "vendor_name": True,
        "vendor_tax_id": True,
        "invoice_number": False,
        "issue_date": True,
        "due_date": False,
        "subtotal_cents": True,
        "total_cents": True,
    }


def test_a_missing_printed_field_is_right_only_when_read_as_missing() -> None:
    printed = _printed(total_cents=None)
    blank = VisionFields(total=None)
    guessed = VisionFields(total=1871.23)
    assert score_fields(blank, printed)["total_cents"] is True
    assert score_fields(guessed, printed)["total_cents"] is False


class _FakeCompletions:
    def __init__(self) -> None:
        self.kwargs: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> VisionFields:
        self.kwargs = kwargs
        return VisionFields(vendor_name="Acme")


class _FakeChat:
    def __init__(self) -> None:
        self.completions = _FakeCompletions()


class _FakeClient:
    def __init__(self) -> None:
        self.chat = _FakeChat()


def test_reader_sends_the_page_image_and_asks_for_vision_fields(tmp_path: Path) -> None:
    image = tmp_path / "page.png"
    image.write_bytes(b"\x89PNG fake")
    client = _FakeClient()
    result = VisionReader(client, model="qwen3-vl:4b").read(image)
    assert result == VisionFields(vendor_name="Acme")
    kwargs = client.chat.completions.kwargs
    assert kwargs["model"] == "qwen3-vl:4b"
    assert kwargs["response_model"] is VisionFields
    assert kwargs["temperature"] == 0
    assert kwargs["reasoning_effort"] == "none"  # thinking exhausts the output budget
    assert kwargs["max_tokens"] >= 1000
    content: list[dict[str, Any]] = kwargs["messages"][-1]["content"]
    url = next(part["image_url"]["url"] for part in content if part["type"] == "image_url")
    assert url == "data:image/png;base64," + base64.b64encode(b"\x89PNG fake").decode()


@pytest.mark.parametrize(
    ("dollars", "cents"),
    [(1234.56, 123456), (0.1, 10), (-1871.23, -187123), (19.99, 1999), (0.0, 0), (None, None)],
)
def test_dollars_to_cents_is_exact_for_two_decimal_amounts(
    dollars: float | None, cents: int | None
) -> None:
    assert dollars_to_cents(dollars) == cents


def test_ollama_address_defaults_to_loopback() -> None:
    assert ollama_base_url({}) == "http://localhost:11434"


def test_ollama_address_accepts_the_docker_host_alias() -> None:
    # Docker Desktop resolves this name to the same machine (ADR 0013).
    url = ollama_base_url({"OLLAMA_BASE_URL": "http://host.docker.internal:11434"})
    assert url == "http://host.docker.internal:11434"


def test_ollama_address_accepts_the_k3d_host_alias() -> None:
    # k3d resolves this name to the same machine, for the cluster's pods (deploy/helm).
    url = ollama_base_url({"OLLAMA_BASE_URL": "http://host.k3d.internal:11434"})
    assert url == "http://host.k3d.internal:11434"


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com:11434",
        "https://localhost:11434",
        "http://user:secret@localhost:11434",
        "http://localhost:11434/v1",
        "http://192.168.1.20:11434",
    ],
)
def test_ollama_address_refuses_anything_off_this_machine(url: str) -> None:
    with pytest.raises(ValueError, match="this machine"):
        ollama_base_url({"OLLAMA_BASE_URL": url})
