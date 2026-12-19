from datetime import UTC, datetime, timedelta
from typing import Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    field_serializer,
    model_validator,
)

from app.models.check_result import CheckStatus


class CheckWindow(BaseModel):
    start: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC) - timedelta(days=1))
    end: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        if self.end <= self.start or self.end - self.start > timedelta(days=90):
            raise ValueError("Period must be positive and no greater than 90 days")
        self.start = self.start.astimezone(UTC)
        self.end = self.end.astimezone(UTC)
        return self


class CheckFilters(BaseModel):
    status: CheckStatus | None = None
    http_status_code: int | None = Field(default=None, ge=100, le=599)
    min_latency_ms: FiniteFloat | None = Field(default=None, ge=0)
    max_latency_ms: FiniteFloat | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_latency_range(self) -> Self:
        if (
            self.min_latency_ms is not None
            and self.max_latency_ms is not None
            and self.min_latency_ms > self.max_latency_ms
        ):
            raise ValueError("Minimum latency must be no greater than maximum latency")
        return self


class UTCResponse(BaseModel):
    @field_serializer(
        "checked_at",
        "created_at",
        "last_checked_at",
        "start",
        "end",
        "first_failed_at",
        "last_failed_at",
        "recovered_at",
        check_fields=False,
    )
    def serialize_utc(self, value: datetime | None) -> str | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


class CheckResponse(UTCResponse):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    service_id: UUID
    checked_at: datetime
    status: CheckStatus
    http_status_code: int | None
    response_time_ms: float | None
    error_message: str | None
    created_at: datetime


class CheckPage(BaseModel):
    items: list[CheckResponse]
    total: int
    limit: int
    offset: int


class ServiceStatus(UTCResponse):
    service_id: UUID
    last_status: CheckStatus | None
    last_checked_at: datetime | None


class ServiceMetrics(ServiceStatus):
    start: datetime
    end: datetime
    total_checks: int
    up_checks: int
    down_checks: int
    uptime_percentage: float | None
    average_response_time_ms: float | None
    p95_response_time_ms: float | None


class IncidentResponse(UTCResponse):
    first_failure_id: UUID
    first_failed_at: datetime
    last_failed_at: datetime
    recovered_at: datetime | None
    is_open: bool
    failure_count: int
    start_truncated: bool
    observed_duration_seconds: float
    max_gap_seconds: float | None


class IncidentPage(UTCResponse):
    items: list[IncidentResponse]
    total: int
    limit: int
    offset: int
    start: datetime
    end: datetime
