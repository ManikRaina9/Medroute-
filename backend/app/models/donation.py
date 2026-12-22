import enum
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text, Float
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from app.database import Base


class DonationStatus(str, enum.Enum):
    LISTED = "listed"
    CLAIMED = "claimed"
    PICKED_UP = "picked_up"
    DELIVERED = "delivered"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class Donation(Base):
    __tablename__ = "donations"

    id = Column(Integer, primary_key=True, index=True)
    donor_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    medicine_id = Column(Integer, ForeignKey("medicines.id"), nullable=False, index=True)
    quantity = Column(Integer, nullable=False, default=1)
    status = Column(String(50), nullable=False, default=DonationStatus.LISTED.value, index=True)
    claimed_by_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    pickup_location = Column(String(500), nullable=True)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    donor = relationship("User", foreign_keys=[donor_id], back_populates="donations")
    claimed_by = relationship("User", foreign_keys=[claimed_by_id], back_populates="claimed_donations")
    medicine = relationship("Medicine", back_populates="donations")
    status_history = relationship(
        "StatusHistory",
        back_populates="donation",
        order_by="StatusHistory.changed_at, StatusHistory.id",
        cascade="all, delete-orphan",
    )
