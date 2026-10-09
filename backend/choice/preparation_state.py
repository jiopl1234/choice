"""Pure transitions for whole candidate preparation; the session commits them."""

from typing import Any

from choice.models import EventState, PreparationRecord
from choice.templates import EventTemplate

TERMINAL_PREPARATION = frozenset({"ready", "failed", "cancelled"})


def cohort(
    records: dict[str, PreparationRecord], job_id: str, **changes: Any
) -> list[PreparationRecord]:
    return [
        PreparationRecord.model_validate({**record.model_dump(), **changes})
        for record in records.values()
        if record.job_id == job_id and record.status not in TERMINAL_PREPARATION
    ]


def cancel_pending(records: dict[str, PreparationRecord], message: str) -> list[PreparationRecord]:
    return [
        record.model_copy(update={"status": "cancelled", "message": message})
        for record in records.values()
        if record.status not in TERMINAL_PREPARATION
    ]


def configured_event(template: EventTemplate, event: EventState) -> EventState:
    config = template.model_dump(
        mode="json",
        include={
            "template_version",
            "content_schema_version",
            "time_of_day",
            "topics",
            "capabilities",
            "modules",
        },
    )
    return EventState.model_validate({**event.model_dump(), "content_config": config})
