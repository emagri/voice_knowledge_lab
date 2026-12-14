import time
import httpx
from .schemas import StepResult


class LlamaServerClient:
    """OpenAI-compatible chat client with bounded generation requests.

    Guarantees (change ``harden-batch-pipeline``):

    - ``max_tokens`` is always an integer and never exceeds ``max_tokens_cap``.
    - Thinking (reasoning) output is requested disabled by default
      (``enable_thinking=False``); if the server returns reasoning content
      anyway, the discrepancy is recorded in step metadata as
      ``reasoning_content_unexpected`` and the reasoning is kept out of the
      returned content.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 600.0,
        max_tokens_cap: int = 4096,
        enable_thinking: bool = False,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.max_tokens_cap = max_tokens_cap
        self.enable_thinking = enable_thinking

    def max_tokens_for(self, user_prompt: str) -> int:
        """Integer token budget: scaled input estimate, hard-capped."""
        estimated_input_tokens = len(user_prompt) // 3
        return min(int(estimated_input_tokens * 1.3), self.max_tokens_cap)

    def chat(
        self,
        step_name: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
    ) -> StepResult:
        start = time.perf_counter()
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": model,
            "temperature": temperature,
            "max_tokens": self.max_tokens_for(user_prompt),
            "repeat_penalty": 1.1,
            "chat_template_kwargs": {
                "enable_thinking": self.enable_thinking,
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        with httpx.Client(timeout=self.timeout_seconds) as client:
            response = client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()

        message = data["choices"][0]["message"]
        content = (message.get("content") or "").strip()
        metadata = {
            "model": model,
            "base_url": self.base_url,
            "enable_thinking": self.enable_thinking,
        }

        reasoning = (message.get("reasoning_content") or "").strip()
        if reasoning and not self.enable_thinking:
            # Server returned reasoning despite thinking being requested off:
            # surface the discrepancy; content excludes reasoning content.
            metadata["reasoning_content_unexpected"] = True

        elapsed = time.perf_counter() - start
        return StepResult(
            step_name=step_name,
            content=content,
            elapsed_seconds=elapsed,
            metadata=metadata,
        )
