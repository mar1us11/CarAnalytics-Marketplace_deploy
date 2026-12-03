from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


BugType = Literal["data", "ui", "filter", "performance", "other"]


class ReviewCreate(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    feedback: str = Field(..., min_length=1, max_length=1500)
    author_name: Optional[str] = Field(default=None, max_length=80)

    @field_validator("feedback")
    @classmethod
    def validate_feedback(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Feedback cannot be empty")
        return cleaned

    @field_validator("author_name")
    @classmethod
    def clean_author_name(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ReviewResponse(BaseModel):
    id: int
    author_name: Optional[str] = None
    rating: int
    feedback: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BugReportCreate(BaseModel):
    type: BugType = "other"
    description: str = Field(..., min_length=1, max_length=4000)
    email: Optional[str] = Field(default=None, max_length=255)
    page_url: Optional[str] = Field(default=None, max_length=500)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Bug description cannot be empty")
        return cleaned

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("page_url")
    @classmethod
    def clean_page_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class BugReportResponse(BaseModel):
    id: int
    status: str = "received"
    created_at: datetime
    web3forms_key: Optional[str] = None
