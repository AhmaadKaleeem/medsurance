"""Decide if a patient count can be shown. Every output uses this one rule."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from medsurance.validation.checks import DataQuality

MINIMUM_COHORT_SIZE = 10


class CohortAnswer(BaseModel):
    """The dataset behind an answer. Both fields are the same for every query of it."""

    model_config = ConfigDict(frozen=True)

    snapshot_id: str
    data_quality: DataQuality


class ReleasedCount(CohortAnswer):
    """A count that is large enough to show."""

    status: Literal["released"] = "released"
    count: int = Field(ge=MINIMUM_COHORT_SIZE)


class SuppressedCount(CohortAnswer):
    """The one answer for each count from 0 to 9. It does not hold the count."""

    status: Literal["suppressed"] = "suppressed"
    count: None = None
    reason: Literal["minimum_cohort_size"] = "minimum_cohort_size"


def release(
    count: int, snapshot_id: str, data_quality: DataQuality
) -> ReleasedCount | SuppressedCount:
    """Return the count, or hide it if fewer than 10 patients match."""
    if count < MINIMUM_COHORT_SIZE:
        return SuppressedCount(snapshot_id=snapshot_id, data_quality=data_quality)
    return ReleasedCount(
        count=count, snapshot_id=snapshot_id, data_quality=data_quality
    )
