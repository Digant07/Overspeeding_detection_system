from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field, HttpUrl


class Vehicle(BaseModel):
    id: int
    vehicle_number: str
    owner_name: str
    email: str
    phone: Optional[str] = None
    address: Optional[str] = None
    vehicle_type: Optional[str] = None

    class Config:
        # FIX: use from_attributes instead of orm_mode (Pydantic v2 compatibility)
        from_attributes = True


class Violation(BaseModel):
    id: int
    challan_id: str
    vehicle_number: str
    speed_kmph: float
    speed_limit_kmph: float
    location: Optional[str] = None
    fine_amount: float
    timestamp: datetime
    image_path: Optional[str] = None
    video_path: Optional[str] = None
    pdf_path: Optional[str] = None
    email_sent: bool = False

    class Config:
        from_attributes = True


class ViolationCreate(BaseModel):
    vehicle_number: str = Field(..., examples=["DL01AB1234"])
    speed_kmph: float = Field(..., gt=0)
    speed_limit_kmph: float = Field(..., gt=0)
    location: Optional[str] = None
    fine_amount: float = Field(..., gt=0)
    timestamp: datetime
    image_path: Optional[str] = None
    video_path: Optional[str] = None
    pdf_path: Optional[str] = None
    email_sent: bool = False


class ProcessVideoResponse(BaseModel):
    message: str
    # FIX: allow multiple challans summary in the response
    total_violations: Optional[int] = None
    challan_id: Optional[str] = None
    vehicle_number: Optional[str] = None
    speed_kmph: Optional[float] = None
    speed_limit_kmph: Optional[float] = None
    fine_amount: Optional[float] = None
    # FIX: payment_link as plain str to avoid HttpUrl validation issues with demo URLs
    payment_link: Optional[str] = None


class VehicleCreate(BaseModel):
    """Schema for registering a new vehicle in the database."""
    vehicle_number: str = Field(..., examples=["DL01AB1234"])
    owner_name: str
    email: str
    phone: Optional[str] = None
    address: Optional[str] = None
    vehicle_type: Optional[str] = None