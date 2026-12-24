from sqlalchemy import CheckConstraint, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class AiSettings(Base):
    __tablename__ = "ai_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_ai_settings_singleton"),
        CheckConstraint("provider IN ('opencode', 'openrouter')", name="ck_ai_settings_provider"),
        CheckConstraint("decision_provider = 'openrouter'", name="ck_ai_settings_decision_provider"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="openrouter")
    model: Mapped[str] = mapped_column(String(255), nullable=False, default="anthropic/claude-haiku-5.5")
    decision_provider: Mapped[str] = mapped_column(String(32), nullable=False, default="openrouter")
    decision_model: Mapped[str] = mapped_column(
        String(255), nullable=False, default="perplexity/pplx-decider-v1.3:free"
    )
    # Ordered fallback chain: first healthy model serves, failures (rate
    # limits, capability errors) move to the next. decision_model is the head.
    decision_models: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
