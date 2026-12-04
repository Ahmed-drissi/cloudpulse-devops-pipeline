from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class LinkCreate(BaseModel):
    """Payload to create a new link."""

    title: str = Field(min_length=1, max_length=120)
    url: HttpUrl
    description: str | None = Field(default=None, max_length=500)


class LinkResponse(BaseModel):
    """Serialized link returned by the API."""

    id: int
    title: str
    url: str
    description: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
