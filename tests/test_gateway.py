import json
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from invoice_processing.gateway import ChatResult, ModelGateway
from invoice_processing.ollama import OllamaProvider


@dataclass
class FakeProvider:
    name = "ollama"
    result: ChatResult
    prompt: str = field(init=False, default="")
    model: str = field(init=False, default="")
    max_output_tokens: int = field(init=False, default=0)

    def chat(self, prompt: str, model: str, max_output_tokens: int) -> ChatResult:
        self.prompt = prompt
        self.model = model
        self.max_output_tokens = max_output_tokens
        if self.result.status == "unavailable":
            raise ConnectionError("local provider unavailable")
        return self.result


def test_gateway_limits_output_and_never_records_prompt_or_response() -> None:
    exporter = InMemorySpanExporter()
    provider = FakeProvider(ChatResult("4111 1111 1111 1111", "qwen3:1.7b", 8, 6))
    tracer_provider = TracerProvider()
    tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))
    gateway = ModelGateway(provider, tracer_provider.get_tracer("test"), max_output_tokens=64)

    result = gateway.complete("What is on my card 4111 1111 1111 1111?", "qwen3:1.7b")

    assert result.status == "ok"
    assert provider.max_output_tokens == 64
    span = exporter.get_finished_spans()[0]
    attributes = span.attributes or {}
    assert attributes["gen_ai.operation.name"] == "chat"
    assert attributes["gen_ai.provider.name"] == "ollama"
    assert "4111 1111 1111 1111" not in repr(attributes)
    assert result.text == "4111 1111 1111 1111"


def test_gateway_returns_unavailable_without_hosted_fallback() -> None:
    provider = FakeProvider(ChatResult("", "qwen3:1.7b", 0, 0, "unavailable"))
    gateway = ModelGateway(provider)

    result = gateway.complete("hello", "qwen3:1.7b")

    assert result.status == "unavailable"
    assert "Ollama" in result.text


def test_ollama_provider_rejects_non_loopback_endpoint() -> None:
    try:
        OllamaProvider("http://192.168.1.5:11434")
    except ValueError as error:
        assert "loopback" in str(error)
    else:
        raise AssertionError("non-loopback model endpoint must be rejected")


def test_ollama_provider_uses_bounded_chat_without_thinking_and_waits_for_slow_model() -> None:
    received: dict[str, object] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            received.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            time.sleep(2.5)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {
                        "model": "qwen3:1.7b",
                        "message": {"content": "Local reply"},
                        "prompt_eval_count": 5,
                        "eval_count": 3,
                    }
                ).encode("utf-8")
            )

        def log_message(self, format: str, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        provider = OllamaProvider(f"http://127.0.0.1:{server.server_port}")
        result = provider.chat("hello", "qwen3:1.7b", 32)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()

    assert received["stream"] is False
    assert received["think"] is False
    assert received["options"] == {"num_predict": 32}
    assert result.text == "Local reply"
    assert result.input_tokens == 5
