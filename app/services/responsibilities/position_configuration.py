"""
Loading of the responsibility positions configured by default and by the institution
"""
import os
from typing import Annotated, Any, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.config import get_app_settings
from app.errors.responsibility_error import ResponsibilityConfigurationError
from app.models.literal import Literal
from app.models.responsibility_positions import GenericPositionCode, LocalPositionCode, \
    POSITION_CODE_SEPARATOR, ResponsibilityPosition
from app.settings import app_settings

DEFAULT_POSITIONS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(app_settings.__file__)), "responsibilities.default.yaml")

_Language = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}$")]
_Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _PositionEntry(BaseModel):
    """An entry of the `positions` list of a configuration file"""
    model_config = ConfigDict(extra="forbid")

    generic_code: GenericPositionCode
    local_code: Optional[LocalPositionCode] = None
    labels: Annotated[dict[_Language, _Label], Field(min_length=1)]

    def to_position(self) -> ResponsibilityPosition:
        """Convert the entry to a position"""
        return ResponsibilityPosition(
            generic_code=self.generic_code,
            local_code=self.local_code,
            labels=[Literal(value=value, language=language)
                    for language, value in self.labels.items()])


def load_configured_positions() -> list[ResponsibilityPosition]:
    """
    Read the default positions, then those of the institution's file, if any. An entry of
    the institution replaces all the labels of the default entry with the same code.

    :return: the configured positions
    :raises ResponsibilityConfigurationError: if a file is missing or invalid
    """
    positions = _read_positions(DEFAULT_POSITIONS_FILE)
    institution_file = get_app_settings().responsibilities_config_file
    if institution_file:
        positions |= _read_positions(institution_file)
    return list(positions.values())


def _read_positions(path: str) -> dict[str, ResponsibilityPosition]:
    positions: dict[str, ResponsibilityPosition] = {}
    for index, entry in enumerate(_read_entries(path), start=1):
        name = _entry_name(index, entry)
        try:
            position = _PositionEntry.model_validate(entry).to_position()
        except ValidationError as error:
            details = "; ".join(
                f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
                for item in error.errors())
            raise ResponsibilityConfigurationError(
                f"Invalid {name} in responsibilities file {path}: {details}") from error
        if position.code in positions:
            raise ResponsibilityConfigurationError(
                f"Duplicate {name} in responsibilities file {path}")
        positions[position.code] = position
    return positions


def _read_entries(path: str) -> list[Any]:
    try:
        with open(path, encoding="utf8") as file:
            content = yaml.safe_load(file)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ResponsibilityConfigurationError(
            f"Cannot read responsibilities file {path}: {error}") from error
    if (not isinstance(content, dict) or set(content) != {"positions"}
            or not isinstance(content["positions"], list)):
        raise ResponsibilityConfigurationError(
            f"Responsibilities file {path} must have a single key, 'positions', holding a list")
    return content["positions"]


def _entry_name(index: int, entry: Any) -> str:
    if not isinstance(entry, dict):
        return f"entry {index}"
    codes = [str(entry[key]) for key in ("generic_code", "local_code")
             if entry.get(key) is not None]
    return f"entry {index} ({POSITION_CODE_SEPARATOR.join(codes)})"
