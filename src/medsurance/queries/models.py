"""The only questions that a researcher can ask.

A cohort is a group of patients who match the same rules. A query is a set of typed
filters. It never holds SQL, a table name or a path.
"""

import re
from collections.abc import Sequence
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)
from pydantic_core import PydanticCustomError

from medsurance.validation.catalog import (
    DIABETES_CODE,
    DRUG_NAMES,
    DRUG_TEXTS,
    HBA1C_CODE,
    LAB_UNITS,
)
from medsurance.validation.checks import OLDEST_AGE

# A drug can have more than one ingredient, such as "acetaminophen / hydrocodone".
INGREDIENTS = frozenset(
    ingredient
    for name in (*DRUG_NAMES.values(), *DRUG_TEXTS.values())
    for ingredient in name.split(" / ")
)

# These texts are fixed, so an error can never repeat what the user typed.
QUERY_ERRORS = {
    "INVALID_QUERY": "A filter is missing, repeated, unknown or has the wrong type.",
    "NO_FILTER": "Give at least one diagnosis, medication or lab filter.",
    "UNKNOWN_MEDICATION": "The medication is not in the catalog.",
    "UNKNOWN_LAB_CODE": "The lab code is not in the catalog.",
    "UNSUPPORTED_UNIT": "The unit does not match the lab test. Check the catalog.",
    "INVALID_NUMBER": "The lab value must be a plain decimal number.",
    "UNSUPPORTED_PRECISION": "The lab value can have 18 digits before the decimal "
    "point and 20 after it. It is never rounded.",
    "AGE_NEEDS_MEDICATION": "The minimum age applies to the first medication, "
    "so it needs a medication filter.",
    "TIMING_NEEDS_MEDICATION_AND_LAB": "The lab timing compares a lab test with the "
    "first medication, so it needs both filters.",
    "PRESET_IS_FIXED": "A preset has its own filters. Remove the other filters.",
}


class QueryError(Exception):
    """A query that is not allowed. The code and the message are safe to show."""

    def __init__(self, code: str) -> None:
        """Take the fixed message of the code."""
        super().__init__(QUERY_ERRORS[code])
        self.code = code


def rule_error(code: str) -> PydanticCustomError:
    """Return a Pydantic error that query_error can turn back into its code."""
    return PydanticCustomError(code, "The query breaks a rule.")


def exact_number(raw: object) -> object:
    """Refuse a value that was rounded, or that Python reads in an unusual way.

    A floating-point 5.7 is not exactly 5.7, and Python reads "5_7" as 57.
    """
    if isinstance(raw, float) or (
        isinstance(raw, str) and not re.fullmatch(r"[+-]?[0-9]+(\.[0-9]+)?", raw)
    ):
        raise rule_error("INVALID_NUMBER")
    return raw


type Operator = Literal["gt", "gte", "eq", "lt", "lte"]
type LabTiming = Literal["any_date", "after_first_medication"]


class LabFilter(BaseModel):
    """One lab test, compared with a value in its reviewed unit."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    code: str
    operator: Operator
    # The published column is DECIMAL(38, 20), so each allowed value is exact.
    value: Annotated[
        Decimal,
        BeforeValidator(exact_number),
        Field(strict=False, max_digits=38, decimal_places=20),
    ]
    unit: str

    @model_validator(mode="after")
    def check_catalog(self) -> Self:
        """Accept only a reviewed test in its one reviewed unit."""
        if self.code not in LAB_UNITS:
            raise rule_error("UNKNOWN_LAB_CODE")
        if self.unit != LAB_UNITS[self.code]:
            raise rule_error("UNSUPPORTED_UNIT")
        return self


class CohortQuery(BaseModel):
    """The filters of one question. A patient must match all of them."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    # There is no reviewed list of diagnoses, so any code in the SNOMED form is allowed.
    # The answer for an unknown code is the same as for a rare one.
    diagnosis_code: Annotated[str, Field(pattern=r"^[0-9]{1,18}$")] | None = None
    medication: str | None = None
    minimum_age_at_first_medication: (
        Annotated[int, Field(ge=0, le=OLDEST_AGE)] | None
    ) = None
    lab: LabFilter | None = None
    lab_timing: LabTiming = "any_date"

    @model_validator(mode="after")
    def check_combination(self) -> Self:
        """Refuse filters that have no meaning without another filter."""
        if self.medication is not None and self.medication not in INGREDIENTS:
            raise rule_error("UNKNOWN_MEDICATION")
        if self.medication is None and self.minimum_age_at_first_medication is not None:
            raise rule_error("AGE_NEEDS_MEDICATION")
        if self.lab_timing == "after_first_medication" and (
            self.medication is None or self.lab is None
        ):
            raise rule_error("TIMING_NEEDS_MEDICATION_AND_LAB")
        if self.diagnosis_code is None and self.medication is None and self.lab is None:
            raise rule_error("NO_FILTER")
        return self


# Type 2 diabetes, adult at the first metformin start, HbA1c above 5.7% on a later day.
OFFICIAL_PRESET = "metformin-hba1c"
OFFICIAL_QUERY = CohortQuery(
    diagnosis_code=DIABETES_CODE,
    medication="metformin",
    minimum_age_at_first_medication=18,
    lab=LabFilter(code=HBA1C_CODE, operator="gt", value=Decimal("5.7"), unit="%"),
    lab_timing="after_first_medication",
)


def query_error(details: Sequence[Any]) -> QueryError:
    """Turn the first Pydantic error into a safe one, without the text of the user."""
    kind = details[0]["type"]
    if kind in ("decimal_max_digits", "decimal_max_places", "decimal_whole_digits"):
        return QueryError("UNSUPPORTED_PRECISION")
    return QueryError(kind if kind in QUERY_ERRORS else "INVALID_QUERY")


def parse_query(filters: object) -> CohortQuery:
    """Check filters from outside the program.

    Raises:
        QueryError: The filters are not allowed.
    """
    try:
        return CohortQuery.model_validate(filters)
    except ValidationError as error:
        # The Pydantic error holds the input, so do not chain it.
        raise query_error(error.errors()) from None
