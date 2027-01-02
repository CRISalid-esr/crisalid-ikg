import re
from pathlib import Path

import pytest

from app.config import get_app_settings
from app.errors.responsibility_error import ResponsibilityConfigurationError
from app.models.responsibility_positions import GenericPositionCode, PositionCategory
from app.services.responsibilities.position_configuration import load_configured_positions

GENERIC_CODES = {code.value for code in GenericPositionCode}

VP_RECHERCHE = """
positions:
  - generic_code: P10
    local_code: VP_RECHERCHE
    labels:
      fr: "Vice-président/Vice-présidente Recherche"
"""


def _labels(position) -> dict[str, str]:
    return {label.language: label.value for label in position.labels}


def _load() -> dict:
    return {position.code: position for position in load_configured_positions()}


def test_defaults_cover_the_registry():
    """The shipped file has a French and an English label for each generic code only"""
    positions = _load()
    assert set(positions) == GENERIC_CODES
    assert all(set(_labels(position)) == {"fr", "en"} for position in positions.values())


def test_local_position_added_to_the_defaults(positions_file):
    """An institution file with one local position keeps every generic code"""
    positions_file(VP_RECHERCHE)
    positions = _load()
    assert set(positions) == GENERIC_CODES | {"P10/VP_RECHERCHE"}
    assert positions["P10/VP_RECHERCHE"].category is PositionCategory.ORGANIZATIONAL


def test_institution_labels_replace_all_default_ones(positions_file):
    """An entry for a generic code replaces its whole label set, and no other"""
    positions_file("""
positions:
  - generic_code: D30
    labels: {fr: "Directeur ou directrice"}
""")
    positions = _load()
    assert _labels(positions["D30"]) == {"fr": "Directeur ou directrice"}
    assert set(_labels(positions["J60"])) == {"fr", "en"}


def test_path_given_by_the_environment(tmp_path, monkeypatch):
    """The file is the one the environment variable designates when settings are created"""
    path = tmp_path / "institution.yaml"
    path.write_text(VP_RECHERCHE, encoding="utf8")
    monkeypatch.setenv("RESPONSIBILITIES_CONFIG_FILE", str(path))
    settings = type(get_app_settings())()
    monkeypatch.setattr(
        "app.services.responsibilities.position_configuration.get_app_settings",
        lambda: settings)
    assert "P10/VP_RECHERCHE" in _load()


@pytest.mark.parametrize("content, reason", [
    ("positions:\n  - {generic_code: Z99, labels: {fr: A}}", "Z99"),
    ("positions:\n  - {generic_code: P10, local_code: A/B, labels: {fr: A}}", "P10/A/B"),
    ("positions:\n  - {generic_code: P10, local_code: VP}", "P10/VP"),
    ("positions:\n  - {generic_code: P10, local_code: VP, labels: {}}", "P10/VP"),
    ("positions:\n  - {generic_code: P10, local_code: VP, labels: {fr: ' '}}", "P10/VP"),
    ("positions:\n  - {generic_code: P10, local-code: VP, labels: {fr: A}}", "local-code"),
    (VP_RECHERCHE + VP_RECHERCHE.replace("\npositions:\n", ""), "P10/VP_RECHERCHE"),
    ("positions:\n  - P10", "entry 1"),
    ("positions: {P10: A}", "positions"),
    ("", "positions"),
    ("positions: [", "Cannot read"),
])
def test_invalid_file_is_rejected(positions_file, content, reason):
    """The error names the file and the faulty entry"""
    path = positions_file(content)
    with pytest.raises(ResponsibilityConfigurationError) as error:
        load_configured_positions()
    assert path in str(error.value)
    assert reason in str(error.value)


def test_missing_file_is_rejected(tmp_path, monkeypatch):
    """The error gives the path of the missing file"""
    path = str(tmp_path / "missing.yaml")
    monkeypatch.setattr(get_app_settings(), "responsibilities_config_file", path)
    with pytest.raises(ResponsibilityConfigurationError, match=re.escape(path)):
        load_configured_positions()


def test_readme_example_is_valid(positions_file):
    """The example given in the documentation can be loaded"""
    readme = (Path(__file__).parents[2] / "README.md").read_text(encoding="utf8")
    examples = re.findall(r"```yaml\n(positions:\n.*?)```", readme, flags=re.DOTALL)
    assert len(examples) == 1
    positions_file(examples[0])
    assert "P10/VP_RECHERCHE" in _load()
