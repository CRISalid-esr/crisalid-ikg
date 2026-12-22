import copy
from typing import Callable

import pytest
import pytest_asyncio

from app.config import get_app_settings
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from tests.fixtures.common import _json_data_from_file, _organization_unit_from_json_data

PROJECT_EVENT_EXAMPLES = [
    "created_tides",
    "deleted_project",
    "unchanged_requested_funding",
    "updated_aborted_project",
    "updated_work_packages",
]


def _project_event_json_data_from_file(base_path, name) -> dict:
    return _json_data_from_file(base_path, f"data/projects/{name}.json")


@pytest.fixture(name="project_event_json_data")
def fixture_project_event_json_data(_base_path) -> Callable[[str], dict]:
    """
    Loader of the projects_event example messages of the CDB contract, by name
    (e.g. "created_tides"). Each call returns a fresh copy.
    """

    def _load(name: str) -> dict:
        return _project_event_json_data_from_file(_base_path, name)

    return _load


PROJECT_PERSON_CKERVELLA_DATA = {
    "names": [{"first_names": [{"value": "Claire", "language": "fr"}],
               "last_names": [{"value": "Kervella", "language": "fr"}]}],
    "identifiers": [{"type": "local", "value": "ckervella"},
                    {"type": "eppn", "value": "ckervella@univ-example.fr"}],
}

PROJECT_RESEARCH_UNIT_LARIV_DATA = {
    "generic_type": "unit",
    "type": "UMR",
    "main_mission": "research",
    "secondary_missions": [],
    "local_types": [],
    "long_labels": [{"value": "Laboratoire des rivages antiques", "language": "fr"}],
    "short_labels": [{"value": "LARIV", "language": "fr"}],
    "descriptions": [],
    "identifiers": [{"type": "local", "value": "U990"},
                    {"type": "nns", "value": "200012345X"}],
    "relationships": [],
    "contacts": [],
}


@pytest_asyncio.fixture(name="persisted_project_person_ckervella")
async def fixture_persisted_project_person_ckervella():
    """
    Internal person with login ckervella, as referenced by the project examples.
    :return: the persisted person, with its uid
    """
    # pylint: disable=import-outside-toplevel
    from app.models.identifier_types import PersonIdentifierType
    from app.models.people import Person
    from app.services.people.people_service import PeopleService
    await PeopleService().create_person(Person(**copy.deepcopy(PROJECT_PERSON_CKERVELLA_DATA)))
    dao = AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db).get_dao(Person)
    return await dao.find_by_identifier(PersonIdentifierType.LOCAL, "ckervella")


@pytest_asyncio.fixture(name="persisted_project_research_unit_lariv")
async def fixture_persisted_project_research_unit_lariv():
    """
    Directory research unit with local identifier U990, as referenced by the project examples.
    :return: the persisted research unit, with its uid
    """
    # pylint: disable=import-outside-toplevel
    from app.models.identifier_types import OrganizationIdentifierType
    from app.models.organization_unit import OrganizationBase
    dao = AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db).get_dao(
        OrganizationBase)
    await dao.create(_organization_unit_from_json_data(
        copy.deepcopy(PROJECT_RESEARCH_UNIT_LARIV_DATA)))
    return await dao.find_by_identifier(OrganizationIdentifierType.LOCAL, "U990")
