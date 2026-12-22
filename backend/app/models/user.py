import enum
from sqlalchemy import Boolean, Column, Integer, String, DateTime
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from app.database import Base


class UserRole(str, enum.Enum):
    DONOR = "donor"
    RECEIVER = "receiver"
    NGO = "ngo"
    ADMIN = "admin"


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(50), nullable=False, default=UserRole.DONOR.value)
    is_verified = Column(Boolean, nullable=False, default=True)
    full_name = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    donations = relationship("Donation", back_populates="donor", foreign_keys="Donation.donor_id")
    claimed_donations = relationship("Donation", back_populates="claimed_by", foreign_keys="Donation.claimed_by_id")
    scan_logs = relationship("ScanLog", back_populates="user")
