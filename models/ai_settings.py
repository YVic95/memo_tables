from sqlalchemy import CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class AiSettings(Base):
    __tablename__ = "ai_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_ai_settings_singleton"),
        CheckConstraint("provider IN ('opencode', 'openrouter')", name="ck_ai_settings_provider"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="openrouter")
    model: Mapped[str] = mapped_column(String(255), nullable=False, default="anthropic/claude-haiku-5.5")
