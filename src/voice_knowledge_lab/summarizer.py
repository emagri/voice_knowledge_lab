from .llm_client import LlamaServerClient
from .schemas import StepResult

SUMMARIZER_SYSTEM_PROMPT = """You are a concise summarization assistant.
Summarize the provided cleaned transcript accurately without inventing facts.
Output:
1. A short paragraph overview (2-4 sentences).
2. Key bullet points covering the main ideas and decisions."""


class TextSummarizer:
    def __init__(
        self,
        client: LlamaServerClient,
        model: str,
        temperature: float = 0.3,
    ) -> None:
        self.client = client
        self.model = model
        self.temperature = temperature

    def summarize(self, cleaned_text: str) -> StepResult:
        user_prompt = f"Summarize the following cleaned text:\n\n{cleaned_text}"
        return self.client.chat(
            step_name="summarizer",
            model=self.model,
            system_prompt=SUMMARIZER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=self.temperature,
        )