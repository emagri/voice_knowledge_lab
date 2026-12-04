import time
import httpx
from .schemas import StepResult


class LlamaServerClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 120.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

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
        
        estimated_input_tokens = len(user_prompt) // 3
        payload = {
            "model": model,
            "temperature": temperature,
            "max_tokens": estimated_input_tokens * 1.3,
            "repeat_penalty": 1.1,
            "chat_template_kwargs": {
                "enable_thinking": False,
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

        content = data["choices"][0]["message"]["content"].strip()
        elapsed = time.perf_counter() - start
        return StepResult(
            step_name=step_name,
            content=content,
            elapsed_seconds=elapsed,
            metadata={"model": model, "base_url": self.base_url},
        )