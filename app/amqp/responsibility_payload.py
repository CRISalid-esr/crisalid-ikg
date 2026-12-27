from typing import Any

from app.models.literal import Literal
from app.models.responsibilities import Responsibility


def serialize_responsibility(responsibility: Responsibility) -> dict[str, Any]:
    """
    Build the part of a responsibility that person and structure events have in common.
    Each event adds the uid of the other end.

    :param responsibility: responsibility to publish
    :return: JSON serializable dictionary
    """
    position = responsibility.position
    start_date, end_date = responsibility.start_date, responsibility.end_date
    return {
        "uid": responsibility.uid,
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
        "source": responsibility.source,
        "position": {
            "code": position.code,
            "generic_code": position.generic_code.value,
            "local_code": position.local_code,
            "category": position.category.value,
            "labels": _serialize_labels(position.labels),
        },
        "labels": _serialize_labels(responsibility.labels),
    }


def _serialize_labels(labels: list[Literal]) -> list[dict[str, str]]:
    return [{"value": label.value, "language": label.language} for label in labels]
