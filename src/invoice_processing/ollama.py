import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from invoice_processing.gateway import ChatResult


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str = "http://localhost:11434", timeout: float = 120.0) -> None:
        parsed = urlparse(base_url)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
        ):
            raise ValueError("Ollama endpoint must be a loopback HTTP URL without credentials")
        self._url = f"{base_url.rstrip('/')}/api/chat"
        self._timeout = timeout

    def chat(self, prompt: str, model: str, max_output_tokens: int) -> ChatResult:
        payload = json.dumps(
            {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "think": False,
                "options": {"num_predict": max_output_tokens},
            }
        ).encode("utf-8")
        request = Request(
            self._url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self._timeout) as response:
                body = json.loads(response.read())
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError, OSError) as error:
            raise ConnectionError("Local Ollama request failed") from error

        return ChatResult(
            body["message"]["content"],
            body.get("model", model),
            body.get("prompt_eval_count"),
            body.get("eval_count"),
        )
