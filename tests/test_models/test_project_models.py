import copy

import pytest
from pydantic import ValidationError

from app.models.projects.project_event import (
    ProjectsEventMessage, ProjectEventType, ProjectKind, EmbeddedPerson, EmbeddedOrganisation,
)
from tests.fixtures.project_fixtures import PROJECT_EVENT_EXAMPLES


@pytest.mark.parametrize("name", PROJECT_EVENT_EXAMPLES)
def test_project_event_fixtures_load(project_event_json_data, name):
    """
    Given the name of a contract example
    When it is loaded through the fixture
    Then a projects_event envelope is returned
    """
    data = project_event_json_data(name)
    assert "projects_event" in data
    assert data["projects_event"]["data"]["kind"] == "project"


@pytest.mark.parametrize("name", PROJECT_EVENT_EXAMPLES)
def test_contract_examples_validate(project_event_json_data, name):
    """
    Given each example message of the CDB contract
    When it is validated against the message models
    Then it is accepted
    """
    message = ProjectsEventMessage.model_validate(project_event_json_data(name))
    assert message.projects_event.data.kind == ProjectKind.PROJECT


def test_created_tides_content(project_event_json_data):
    """
    Given the created_tides example
    When it is validated
    Then uids, nested entities and discriminated agents are exposed
    """
    event = ProjectsEventMessage.model_validate(
        project_event_json_data("created_tides")).projects_event
    assert event.type == ProjectEventType.CREATED
    project = event.data
    assert project.uid == "oscar:project:1042"
    assert project.acronym == "TIDES"
    assert len(project.contributions) == 4
    assert isinstance(project.contributions[0].contributor, EmbeddedPerson)
    assert isinstance(project.contributions[2].contributor, EmbeddedOrganisation)
    assert project.contributions[2].funding == "oscar:activity:2087"
    funding = project.fundings[0]
    assert funding.uid == "oscar:activity:2087"
    assert funding.identifier_value("local") == "2025DRI01234"
    assert funding.application.uid == "oscar:activity:2087:application"
    assert funding.monetary_amount.value == "184300.00"


def test_work_packages_are_nested(project_event_json_data):
    """
    Given the updated_work_packages example
    When it is validated
    Then the parts are exposed with their kind
    """
    project = ProjectsEventMessage.model_validate(
        project_event_json_data("updated_work_packages")).projects_event.data
    uids = [node.uid for node in project.iter_nodes()]
    assert uids == ["oscar:project:2001", "oscar:workpackage:31", "oscar:workpackage:32"]
    assert all(p.kind == ProjectKind.WORK_PACKAGE for p in project.parts)


def test_unknown_field_is_rejected(project_event_json_data):
    """
    Given a message carrying a field the contract does not define
    When it is validated
    Then it is rejected
    """
    data = project_event_json_data("created_tides")
    data["projects_event"]["data"]["fundings"][0]["unexpected"] = "value"
    with pytest.raises(ValidationError):
        ProjectsEventMessage.model_validate(data)


def test_unknown_envelope_field_is_rejected(project_event_json_data):
    """
    Given a message with an unknown field at the envelope level
    When it is validated
    Then it is rejected
    """
    data = project_event_json_data("created_tides")
    data["extra"] = {}
    with pytest.raises(ValidationError):
        ProjectsEventMessage.model_validate(data)


@pytest.mark.parametrize("path", [
    ("data",),
    ("data", "contributions", 0),
    ("data", "fundings", 0),
    ("data", "fundings", 0, "application"),
    ("data", "contributions", 0, "contributor"),
])
def test_missing_oscar_identifier_is_rejected(project_event_json_data, path):
    """
    Given a message where an entity has no identifier of type oscar
    When it is validated
    Then it is rejected
    """
    data = project_event_json_data("created_tides")
    entity = data["projects_event"]
    for key in path:
        entity = entity[key]
    entity["identifiers"] = [i for i in entity["identifiers"] if i["type"] != "oscar"]
    if not entity["identifiers"]:
        entity["identifiers"] = [{"type": "local", "value": "X"}]
    with pytest.raises(ValidationError):
        ProjectsEventMessage.model_validate(data)


def test_missing_oscar_identifier_on_part_is_rejected(project_event_json_data):
    """
    Given a message where a work package has no identifier of type oscar
    When it is validated
    Then it is rejected
    """
    data = project_event_json_data("updated_work_packages")
    data["projects_event"]["data"]["parts"][0]["identifiers"] = [
        {"type": "local", "value": "WP1"}]
    with pytest.raises(ValidationError):
        ProjectsEventMessage.model_validate(data)


def test_two_oscar_identifiers_are_rejected(project_event_json_data):
    """
    Given a funding with two identifiers of type oscar
    When it is validated
    Then it is rejected
    """
    data = project_event_json_data("created_tides")
    data["projects_event"]["data"]["fundings"][0]["identifiers"].append(
        {"type": "oscar", "value": "oscar:activity:9999"})
    with pytest.raises(ValidationError):
        ProjectsEventMessage.model_validate(data)


def test_bad_enum_value_is_rejected(project_event_json_data):
    """
    Given a contribution with a role outside the contract
    When it is validated
    Then it is rejected
    """
    data = project_event_json_data("created_tides")
    data["projects_event"]["data"]["contributions"][0]["role"] = "author"
    with pytest.raises(ValidationError):
        ProjectsEventMessage.model_validate(data)


def test_top_level_must_be_project(project_event_json_data):
    """
    Given a message whose top-level node is a work package
    When it is validated
    Then it is rejected
    """
    data = project_event_json_data("updated_work_packages")
    data["projects_event"]["data"]["kind"] = "work_package"
    with pytest.raises(ValidationError):
        ProjectsEventMessage.model_validate(data)


def test_data_hash_is_stable(project_event_json_data):
    """
    Given the same project data under two event types
    When their hash is computed
    Then it is equal, and differs when the data changes
    """
    data = project_event_json_data("deleted_project")
    other = copy.deepcopy(project_event_json_data("unchanged_requested_funding"))
    first = ProjectsEventMessage.model_validate(data).projects_event
    second = ProjectsEventMessage.model_validate(other).projects_event
    assert first.data_hash() == second.data_hash()
    other["projects_event"]["data"]["status"] = "ongoing"
    third = ProjectsEventMessage.model_validate(other).projects_event
    assert third.data_hash() != first.data_hash()
