from sqlalchemy import Column, Integer, String, DateTime
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from app.database import Base


class Medicine(Base):
    __tablename__ = "medicines"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), index=True, nullable=False)
    strength = Column(String(100), nullable=True)  # e.g., "500mg"
    expiry = Column(String(50), nullable=True)     # e.g., "YYYY-MM" or "2026-11-30"
    batch_number = Column(String(100), nullable=True)
    manufacturer = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    donations = relationship("Donation", back_populates="medicine")
