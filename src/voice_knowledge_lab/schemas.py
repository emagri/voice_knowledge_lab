from pydantic import BaseModel, Field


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