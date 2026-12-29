"""Offline deterministic provider used by the starter Promptfoo suite."""

import sys

from invoice_processing.gateway import ChatResult, ModelGateway


class DeterministicProvider:
    name = "deterministic"

    def chat(self, prompt: str, model: str, max_output_tokens: int) -> ChatResult:
        del max_output_tokens
        output = (
            "Hello, eval." if prompt == "Say hello in one short sentence." else "Unknown prompt."
        )
        return ChatResult(output, model)


def main() -> None:
    prompt = sys.argv[1]
    result = ModelGateway(DeterministicProvider()).complete(prompt, "fixture-v1")
    print(result.text)


if __name__ == "__main__":
    main()
