from typing import Literal, Optional
from pydantic import BaseModel, Field

GSPaper = Literal["GS1", "GS2", "GS3", "GS4", "Prelims"]


class RawArticle(BaseModel):
    uid: str
    title: str
    summary: str
    url: str
    source_name: str
    section: str
    priority: int
    published_ts: float
    secondary_context: str = ""  # Populated when duplicate PIB/IE stories merge


class TriageDecision(BaseModel):
    uid: str = Field(description="Exact uid from the input candidate list")
    keep: bool = Field(description="True ONLY if relevance_score >= 7 and directly UPSC-relevant")
    relevance_score: int = Field(ge=1, le=10)
    gs_paper: GSPaper
    micro_topic: str = Field(description="Concise syllabus sub-topic, e.g. 'Polity - Federalism'")
    drop_reason: Optional[str] = Field(default=None, description="Short reason if keep is False")


class TriageBatchResponse(BaseModel):
    decisions: list[TriageDecision]


class GeneratedCard(BaseModel):
    headline: str = Field(description="Clean, factual, clickbait-free headline (max 14 words)")
    actual_news: str = Field(
        description="Top card block: 35-45 words strictly stating what happened today. Zero fluff."
    )
    upsc_explanation: str = Field(
        description="Bottom card block: 2-3 plain-English sentences explaining the core policy, law, or mechanism."
    )
    static_anchor: str = Field(
        description="Exact textbook chapter anchor, e.g. 'Laxmikanth - Ch. 14 Centre-State Relations'"
    )
    prelims_trigger: str = Field(
        description="1 crisp bullet naming the Act, Ministry, Body, Index, Species, or Term UPSC can ask in MCQ."
    )
    mains_angle: str = Field(
        description="1 crisp sentence giving a balanced argument, challenge, or Way Forward for Mains."
    )
    gs_paper: GSPaper
    micro_topic: str