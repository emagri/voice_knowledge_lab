from pathlib import Path

from pydantic import BaseModel, Field


class PipelineStepError(Exception):
    """A pipeline step failed; carries context for partial-run reporting.

    Attributes:
        step_name: which pipeline step failed (``stt``, ``cleaner``, ``summarizer``).
        run_dir: location of the run directory holding any artifacts written
            before the failure (``None`` if the failure happened before the
            run directory was created).
        chunk_index: index of the failing chunk when the step processes
            input in chunks (``None`` when not chunked or not applicable).
        cause: the original exception, if any.
    """

    def __init__(
        self,
        step_name: str,
        run_dir: str | Path | None = None,
        chunk_index: int | None = None,
        cause: BaseException | None = None,
    ) -> None:
        self.step_name = step_name
        self.run_dir = Path(run_dir) if run_dir is not None else None
        self.chunk_index = chunk_index
        self.cause = cause
        detail = f"pipeline step '{step_name}' failed"
        if chunk_index is not None:
            detail += f" (chunk {chunk_index})"
        if cause is not None:
            detail += f": {cause}"
        super().__init__(detail)


class StepResult(BaseModel):
    step_name: str
    content: str
    elapsed_seconds: float
    metadata: dict[str, str | float | int | None] = Field(default_factory=dict)


class PipelineRunOutput(BaseModel):
    audio_path: str
    raw_transcript: str
    cleaned_text: str
    summary: str
    timings_seconds: dict[str, float]



class ConceptNode(BaseModel):
    id: str
    label: str
    category: str = "concept"
    summary: str = ""


class ConceptEdge(BaseModel):
    source: str
    target: str
    relation: str


class ConceptMap(BaseModel):
    root_topic: str
    nodes: list[ConceptNode] = Field(default_factory=list)
    edges: list[ConceptEdge] = Field(default_factory=list)


class HyperlinkSpan(BaseModel):
    term: str
    target_node_id: str | None = None
    note: str = ""


class HypertextDocument(BaseModel):
    title: str
    markdown_body: str           # Uses [[term]] markers for clickable concepts
    links: list[HyperlinkSpan] = Field(default_factory=list)