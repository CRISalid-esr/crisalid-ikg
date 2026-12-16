import json

from aio_pika import Exchange

from app.amqp.amqp_message_publisher import AMQPMessagePublisher
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.models.document import Document
from app.models.identifier_types import PersonIdentifierType
from app.models.organization_unit import OrganizationBase, unitAdapter
from app.models.people import Person
from tests.test_utils.comparaison import force_dict_inner_list_ordering


async def test_publish_fetch_publications_taks(
        mocked_exchange: Exchange,
        persisted_person_a_pydantic_model: Person,
):
    """
    Test that a task message to fetch publication is published to the AMQP queue when the publish
    method is called.
    :param mocked_exchange:
    :param persisted_person_a_pydantic_model:
    :return:
    """
    # pylint: disable=duplicate-code
    dao = AbstractDAOFactory().get_dao_factory("neo4j").get_dao(Person)
    local_identifier = persisted_person_a_pydantic_model.get_identifier(PersonIdentifierType.LOCAL)
    persisted_person_a_pydantic_model = await dao.find_by_identifier(local_identifier.type,
                                                                     local_identifier.value)
    publisher = AMQPMessagePublisher(mocked_exchange)
    expected_sent_message_payload = {
        "type": "person",
        "reply": True,
        "identifiers_safe_mode": False,
        "events": ["created", "updated", "deleted", "unchanged"],
        "harvesters": ["idref", "scanr", "hal", "openalex", "scopus"],
        "force_recompute": False,
        "fields": {
            "name": "John Doe",
            "identifiers": [
                {"type": PersonIdentifierType.LOCAL.value, "value": "jdoe@univ-domain.edu"},
                {"type": PersonIdentifierType.ORCID.value, "value": "0000-0001-2345-6789"}
            ]
        }
    }
    expected_sent_message_routing_key = "task.entity.references.retrieval.batch"
    await publisher.publish(AMQPMessagePublisher.MessageType.TASK,
                            AMQPMessagePublisher.TaskMessageSubtype.PUBLICATION_RETRIEVAL,
                            {"person_uid": persisted_person_a_pydantic_model.uid})
    mocked_exchange.publish.assert_called_once()
    message = mocked_exchange.publish.call_args[1]["message"]
    assert mocked_exchange.publish.call_args[1]["routing_key"] == expected_sent_message_routing_key
    actual_payload = json.loads(message.body)
    expected_payload = expected_sent_message_payload

    force_dict_inner_list_ordering(actual_payload, 'fields', 'identifiers')
    force_dict_inner_list_ordering(expected_payload, 'fields', 'identifiers')

    assert actual_payload == expected_payload


async def test_publish_fetch_publications_task_with_force_recompute(
        mocked_exchange: Exchange,
        persisted_person_a_pydantic_model: Person,
):
    """
    Test that the force_recompute flag of the content is sent in the retrieval task.
    :param mocked_exchange:
    :param persisted_person_a_pydantic_model:
    :return:
    """
    publisher = AMQPMessagePublisher(mocked_exchange)
    await publisher.publish(AMQPMessagePublisher.MessageType.TASK,
                            AMQPMessagePublisher.TaskMessageSubtype.PUBLICATION_RETRIEVAL,
                            {"person_uid": persisted_person_a_pydantic_model.uid,
                             "harvesters": None,
                             "force_recompute": True})
    mocked_exchange.publish.assert_called_once()
    message = mocked_exchange.publish.call_args[1]["message"]
    actual_payload = json.loads(message.body)
    assert actual_payload["force_recompute"] is True


async def test_publish_person_event(
        mocked_exchange: Exchange,
        persisted_person_a_pydantic_model: Person,
):
    """
    Test that an event message for a creted person is published to the AMQP queue when the publish
    method is called.
    :param mocked_exchange:
    :param person_a_pydantic_model:
    :return:
    """
    # pylint: disable=duplicate-code
    publisher = AMQPMessagePublisher(mocked_exchange)
    expected_sent_message_routing_key = "event.people.person.created.batch"
    await publisher.publish(AMQPMessagePublisher.MessageType.EVENT,
                            AMQPMessagePublisher.EventMessageSubtype.PERSON_CREATED,
                            {"person_uid": persisted_person_a_pydantic_model.uid})
    mocked_exchange.publish.assert_called_once()
    message = mocked_exchange.publish.call_args[1]["message"]
    assert mocked_exchange.publish.call_args[1]["routing_key"] == expected_sent_message_routing_key
    message_body = json.loads(message.body)
    assert message_body['event'] == 'created'
    assert message_body['type'] == 'person'
    assert message_body['fields']['display_name'] == 'John Doe'
    assert message_body['fields']['external'] is False
    assert message_body['fields']['first_name'] == 'John'
    assert message_body['fields']['last_name'] == 'Doe'
    assert message_body['fields']['uid'] == 'local-jdoe@univ-domain.edu'

    expected_identifiers = [
        {'type': 'orcid', 'value': '0000-0001-2345-6789'},
        {'type': 'local', 'value': 'jdoe@univ-domain.edu'}
    ]
    assert all(
        any(identifier == expected for identifier in message_body['fields']['identifiers']) for
        expected in expected_identifiers)


async def test_publish_structure_event_research_unit(
        mocked_exchange: Exchange,
        persisted_research_unit_a_pydantic_model: OrganizationBase,
):
    """Test that a created event for a research unit carries all model fields."""
    # pylint: disable=duplicate-code
    publisher = AMQPMessagePublisher(mocked_exchange)
    await publisher.publish(
        AMQPMessagePublisher.MessageType.EVENT,
        AMQPMessagePublisher.EventMessageSubtype.STRUCTURE_CREATED,
        {"structure_uid": persisted_research_unit_a_pydantic_model.uid})
    mocked_exchange.publish.assert_called_once()
    message = mocked_exchange.publish.call_args[1]["message"]
    assert (mocked_exchange.publish.call_args[1]["routing_key"]
            == "event.structures.structure.created.batch")
    message_body = json.loads(message.body)
    fields = message_body['fields']
    assert message_body['event'] == 'created'
    assert message_body['type'] == 'unit'
    assert fields['uid'] == 'local-U123'
    assert fields['national_type'] == 'UMR'
    assert fields['main_mission'] == 'research'
    assert fields['secondary_missions'] == []
    assert fields['local_types'] == []
    assert fields['memberships'] == []
    assert fields['parents'] == []
    assert 'hal_collection' not in fields
    assert fields['electronical_addresses'] == []
    expected_identifiers = [
        {'type': 'ror', 'value': '123456'},
        {'type': 'local', 'value': 'U123'},
        {'type': 'nns', 'value': '200012123S'}
    ]
    assert all(
        any(identifier == expected for identifier in fields['identifiers'])
        for expected in expected_identifiers)
    expected_long_labels = [
        {'language': 'fr', 'value': 'Laboratoire toto'},
        {'language': 'en', 'value': 'Foobar Laboratory'}
    ]
    assert all(
        any(label == expected for label in fields['long_labels'])
        for expected in expected_long_labels)
    expected_descriptions = [
        {'language': 'fr', 'value': 'Un laboratoire de recherche fictif'},
        {'language': 'en', 'value': 'An imaginary laboratory'}
    ]
    assert all(
        any(description == expected for description in fields['descriptions'])
        for expected in expected_descriptions)


async def test_publish_structure_event_institution(
        mocked_exchange: Exchange,
        persisted_institution_a_pydantic_model: OrganizationBase,
):
    """Test that a created event for an institution carries all model fields
    and no unit-specific fields."""
    publisher = AMQPMessagePublisher(mocked_exchange)
    await publisher.publish(
        AMQPMessagePublisher.MessageType.EVENT,
        AMQPMessagePublisher.EventMessageSubtype.STRUCTURE_CREATED,
        {"structure_uid": persisted_institution_a_pydantic_model.uid})
    mocked_exchange.publish.assert_called_once()
    message = mocked_exchange.publish.call_args[1]["message"]
    assert (mocked_exchange.publish.call_args[1]["routing_key"]
            == "event.structures.structure.created.batch")
    message_body = json.loads(message.body)
    fields = message_body['fields']
    assert message_body['event'] == 'created'
    assert message_body['type'] == 'institution'
    assert fields['uid'] == 'local-EXAMPLE-UNIV-001'
    assert fields['national_type'] == 'UNIV'
    assert fields['memberships'] == []
    assert fields['parents'] == []
    assert 'main_mission' not in fields
    assert 'secondary_missions' not in fields
    expected_identifiers = [
        {'type': 'local', 'value': 'EXAMPLE-UNIV-001'},
        {'type': 'uai', 'value': 'UAI001'}
    ]
    assert all(
        any(identifier == expected for identifier in fields['identifiers'])
        for expected in expected_identifiers)
    expected_long_labels = [
        {'language': 'en', 'value': 'Example University'},
        {'language': 'fr', 'value': 'Université Exemple'}
    ]
    assert all(
        any(label == expected for label in fields['long_labels'])
        for expected in expected_long_labels)


async def test_publish_structure_event_institution_subdivision(
        mocked_exchange: Exchange,
        persisted_institution_subdivision_a_pydantic_model: OrganizationBase,
):
    """Test that a created event for an institution subdivision carries all model fields."""
    publisher = AMQPMessagePublisher(mocked_exchange)
    await publisher.publish(
        AMQPMessagePublisher.MessageType.EVENT,
        AMQPMessagePublisher.EventMessageSubtype.STRUCTURE_CREATED,
        {"structure_uid": persisted_institution_subdivision_a_pydantic_model.uid})
    mocked_exchange.publish.assert_called_once()
    message = mocked_exchange.publish.call_args[1]["message"]
    message_body = json.loads(message.body)
    fields = message_body['fields']
    assert message_body['event'] == 'created'
    assert message_body['type'] == 'institution_subdivision'
    assert fields['uid'] == 'local-FAC-EXAMPLE-001'
    assert fields['national_type'] == 'FAC'
    assert fields['memberships'] == []
    # parent (PART_OF univ) is not created because institution_a is not persisted in this test
    assert 'main_mission' not in fields
    expected_identifiers = [
        {'type': 'local', 'value': 'FAC-EXAMPLE-001'}
    ]
    assert all(
        any(identifier == expected for identifier in fields['identifiers'])
        for expected in expected_identifiers)


async def test_publish_document_event(
        test_app,  # pylint: disable=unused-argument
        mocked_exchange: Exchange,
        document_persisted_model: Document,
):
    """
    Test that an event message for a created document is published to the AMQP queue
    :param test_app: only used to attach blinker signal listeners
    :param mocked_exchange:
    :param document_persisted_model:
    :return:
    """
    publisher = AMQPMessagePublisher(mocked_exchange)
    expected_sent_message_routing_key = "event.documents.document.created.batch"
    await publisher.publish(AMQPMessagePublisher.MessageType.EVENT,
                            AMQPMessagePublisher.EventMessageSubtype.DOCUMENT_CREATED,
                            {"document_uid": document_persisted_model.uid})
    mocked_exchange.publish.assert_called_once()
    message = mocked_exchange.publish.call_args[1]["message"]
    assert mocked_exchange.publish.call_args[1]["routing_key"] == expected_sent_message_routing_key
    message_body = json.loads(message.body)
    assert message_body['event'] == 'created'
    assert message_body['type'] == 'document'
    assert message_body['fields']['uid'] == document_persisted_model.uid
    expected_titles = [{'language': 'en', 'value': 'Example Article with DOI'}]
    assert all(
        any(title == expected for title in message_body['fields']['titles']) for expected in
        expected_titles)


async def test_publish_structure_event_with_hal_collection(
        mocked_exchange: Exchange,
        research_unit_a_json_data: dict,
):
    """Test that a structure event carries hal_collection when set."""
    org = unitAdapter.validate_python(
        {**research_unit_a_json_data, "hal_collection": "https://hal.science/FL"})
    dao = AbstractDAOFactory().get_dao_factory("neo4j").get_dao(OrganizationBase)
    await dao.create(org)
    publisher = AMQPMessagePublisher(mocked_exchange)
    await publisher.publish(
        AMQPMessagePublisher.MessageType.EVENT,
        AMQPMessagePublisher.EventMessageSubtype.STRUCTURE_CREATED,
        {"structure_uid": org.uid})
    message = mocked_exchange.publish.call_args[1]["message"]
    fields = json.loads(message.body)['fields']
    assert fields['hal_collection'] == "https://hal.science/FL"


async def test_publish_structure_event_with_website_address(
        mocked_exchange: Exchange,
        research_unit_a_json_data: dict,
):
    """Test that a structure event carries the stored website address."""
    org = unitAdapter.validate_python({
        **research_unit_a_json_data,
        "contacts": [{"type": "electronical_address", "format": "website_address",
                      "value": {"uri": "https://www.ihmc.ens.fr"}}],
    })
    dao = AbstractDAOFactory().get_dao_factory("neo4j").get_dao(OrganizationBase)
    await dao.create(org)
    publisher = AMQPMessagePublisher(mocked_exchange)
    await publisher.publish(
        AMQPMessagePublisher.MessageType.EVENT,
        AMQPMessagePublisher.EventMessageSubtype.STRUCTURE_CREATED,
        {"structure_uid": org.uid})
    message = mocked_exchange.publish.call_args[1]["message"]
    fields = json.loads(message.body)['fields']
    assert fields['electronical_addresses'] == [{"uri": "https://www.ihmc.ens.fr"}]
