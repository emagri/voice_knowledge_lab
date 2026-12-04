from .llm_client import LlamaServerClient
from .schemas import StepResult

CLEANER_SYSTEM_PROMPT = """You are a transcript cleaning assistant.
Fix punctuation, capitalization, sentence boundaries, filler words (like "um", "uh"), and obvious speech-to-text typos.
Do NOT add new facts, opinions, or assumptions. Preserve the speaker's original meaning and tone.
Return only the cleaned transcript text."""


class TranscriptCleaner:
    def __init__(
        self,
        client: LlamaServerClient,
        model: str,
        temperature: float = 0.3,
    ) -> None:
        self.client = client
        self.model = model
        self.temperature = temperature

    def clean(self, raw_transcript: str) -> StepResult:
        user_prompt = f"Clean this raw speech transcript:\n\n{raw_transcript}"
        return self.client.chat(
            step_name="cleaner",
            model=self.model,
            system_prompt=CLEANER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=self.temperature,
        )