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
        details: structured context about the failure (e.g. ``{"engine": ...,
            "language": ...}`` for an empty-transcription STT failure).
    """

    def __init__(
        self,
        step_name: str,
        run_dir: str | Path | None = None,
        chunk_index: int | None = None,
        cause: BaseException | None = None,
        details: dict | None = None,
    ) -> None:
        self.step_name = step_name
        self.run_dir = Path(run_dir) if run_dir is not None else None
        self.chunk_index = chunk_index
        self.cause = cause
        self.details = details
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


class WordTiming(BaseModel):
    """A single word with absolute offsets in the source recording.

    Carried on :class:`SttSegment` when the decoder runs with word timestamps
    so turn formation can split a segment at a speaker change without ever
    cutting mid-word. Memory-only: word timings are not persisted in the turn
    artifacts.
    """

    word: str
    start_seconds: float
    end_seconds: float


class SttSegment(BaseModel):
    """A whisper segment with absolute offsets in the source recording.

    Batch-path transcription output (change add-speaker-turns-to-batch-pipeline):
    ``stt.py`` returns segments instead of joining text into a single string, so
    downstream turn formation can place every utterance in time. Offsets are
    always measured from the beginning of the source recording, never from the
    beginning of a transcription slice. ``words`` is empty when the decoder ran
    without word timestamps.
    """

    start_seconds: float
    end_seconds: float
    text: str
    words: list[WordTiming] = Field(default_factory=list)


class BatchSttResult(BaseModel):
    """Result of a batch STT step: segments plus timing and language metadata."""

    segments: list[SttSegment] = Field(default_factory=list)
    elapsed_seconds: float
    metadata: dict[str, str | float | int | None] = Field(default_factory=dict)


class Turn(BaseModel):
    """One speaker turn: who spoke, when, and what was said.

    ``speaker`` is required. ``start_seconds`` / ``end_seconds`` are absolute
    offsets for audio-derived turns; text-derived turns carry no times and
    leave them ``None`` (change generalized-text-input).
    """

    index: int
    start_seconds: float | None = None
    end_seconds: float | None = None
    speaker: str
    text: str


class BatchCleanResult(BaseModel):
    """Result of a batch cleaning step: a turn list plus timing metadata.

    The cleaned list always has exactly the turns of the input (same count,
    same order); only ``text`` is replaced.
    """

    turns: list[Turn] = Field(default_factory=list)
    elapsed_seconds: float
    metadata: dict[str, str | float | int | None] = Field(default_factory=dict)


class SpeakerSpan(BaseModel):
    """A diarizer output span: a time range attributed to a voice label."""

    start_seconds: float
    end_seconds: float
    label: str


class SpeakerRoster(BaseModel):
    """Optional caller-supplied list of participant names.

    A hint, never a constraint: the number of names is never validated
    against the number of detected labels (see the speaker-turns spec).
    """

    names: list[str] = Field(default_factory=list)


class SpeakerAttribution(BaseModel):
    """Record of how speaker labels were produced for a run.

    Written into ``run_summary.json`` so a wrong mapping is diagnosable after
    the fact: ``detection_status`` is ``"ok"`` when diarization ran,
    ``"disabled"`` when it was off by configuration, and ``"unavailable"``
    when it was enabled but failed (the run then degrades to one constant
    label). ``label_to_name`` is the resolved mapping, in order of first
    appearance in the audio.
    """

    detection_enabled: bool
    detection_status: str  # "ok" | "disabled" | "unavailable"
    label_to_name: dict[str, str] = Field(default_factory=dict)
    detected_label_count: int = 0
    failure_reason: str | None = None


class PipelineRunOutput(BaseModel):
    audio_path: str
    # Ingestion mode (change rationalize-modes-and-target-language): always
    # "batch" for the batch pipeline; recorded in run_summary.json.
    mode: str = "batch"
    # Input provenance (change video-url-ingestion): "url" when the batch
    # input was a remote media URL resolved to 00_audio.mp3 first, "file"
    # for a local path (no resolution step, audio_path is the input as given).
    input_kind: str = "file"
    source_url: str | None = None
    raw_turns: list[Turn] = Field(default_factory=list)
    cleaned_turns: list[Turn] = Field(default_factory=list)
    # ``None`` only on failure-path partial run summaries (a run that failed
    # after STT records the transcription language but has no summary).
    summary: str | None = None
    timings_seconds: dict[str, float]
    speaker_attribution: SpeakerAttribution | None = None
    # Transcription engine that produced the raw turns (batch audio runs:
    # "faster-whisper" or "tinyasr"; None for text runs). Recorded in
    # run_summary.json (change add-stt-engine-selection).
    stt_engine: str | None = None
    # Language actually used for transcription (requested/forced language for
    # forced-language engines, detected language when the engine auto-detects;
    # change fix-stt-empty-and-summary-language). Recorded in run_summary.json.
    stt_language: str | None = None
    # Per-step metadata written into run_summary.json (e.g. the cleaner's
    # chunk/unparseable/implausible counts, change
    # fix-cleaned-turn-parsing-and-diarization-env).
    steps: dict[str, dict[str, str | float | int | None]] = Field(default_factory=dict)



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