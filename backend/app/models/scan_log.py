from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from app.database import Base


class ScanLog(Base):
    __tablename__ = "scan_log"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    parsed_name = Column(String(255), nullable=False)
    parsed_strength = Column(String(100), nullable=False)
    parsed_expiry = Column(String(50), nullable=False)
    is_expired = Column(Boolean, nullable=False, default=False)
    latency_ms = Column(Float, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    user = relationship("User", back_populates="scan_logs")
