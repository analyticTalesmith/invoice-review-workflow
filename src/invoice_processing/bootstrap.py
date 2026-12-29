"""Composition root for application dependencies."""

import os

from invoice_processing.gateway import ModelGateway
from invoice_processing.ollama import OllamaProvider
from invoice_processing.telemetry import create_tracer_provider


def main() -> None:
    """Run one local model step and print its result."""
    provider = create_tracer_provider(
        os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4317")
    )
    try:
        gateway = ModelGateway(
            OllamaProvider(os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")),
            provider.get_tracer("invoice_processing.agent"),
        )
        result = gateway.complete(
            "Say hello in one short sentence.",
            os.environ.get("OLLAMA_MODEL", "qwen3:1.7b"),
        )
        print(result.text)
    finally:
        provider.shutdown()
