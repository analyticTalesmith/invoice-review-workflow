from dataclasses import dataclass
from typing import Literal, Protocol

from opentelemetry import trace
from opentelemetry.trace import Tracer


@dataclass(frozen=True)
class ChatResult:
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    status: Literal["ok", "unavailable"] = "ok"


class ChatProvider(Protocol):
    name: str

    def chat(self, prompt: str, model: str, max_output_tokens: int) -> ChatResult: ...


class ModelGateway:
    def __init__(
        self,
        provider: ChatProvider,
        tracer: Tracer | None = None,
        max_output_tokens: int = 256,
    ) -> None:
        self._provider = provider
        self._tracer = tracer or trace.get_tracer("invoice_processing.model_gateway")
        self._max_output_tokens = max_output_tokens

    def complete(self, prompt: str, model: str) -> ChatResult:
        with self._tracer.start_as_current_span("chat") as span:
            span.set_attribute("gen_ai.operation.name", "chat")
            span.set_attribute("gen_ai.provider.name", self._provider.name)
            span.set_attribute("gen_ai.request.model", model)
            try:
                result = self._provider.chat(prompt, model, self._max_output_tokens)
            except ConnectionError, TimeoutError, OSError:
                span.set_attribute("gen_ai.response.status", "unavailable")
                return ChatResult(
                    "Local Ollama is unavailable. Start it and verify the configured model.",
                    model,
                    status="unavailable",
                )

            span.set_attribute("gen_ai.response.model", result.model)
            span.set_attribute("gen_ai.response.status", result.status)
            if result.input_tokens is not None:
                span.set_attribute("gen_ai.usage.input_tokens", result.input_tokens)
            if result.output_tokens is not None:
                span.set_attribute("gen_ai.usage.output_tokens", result.output_tokens)
            return result
