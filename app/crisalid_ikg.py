import asyncio
import sys

from aiormq import AMQPConnectionError
from fastapi import FastAPI
from loguru import logger
from pydantic import ValidationError

from app.amqp.amqp_interface import AMQPInterface
from app.config import get_app_settings
from app.errors.conflict_error import conflicting_entity_error_handler, ConflictError
from app.errors.not_found_error import not_found_entity_error_handler, NotFoundError
from app.errors.reference_owner_not_found_error import ReferenceOwnerNotFoundError, \
    not_found_reference_owner_error_handler
from app.errors.validation_error import invalid_entity_error_handler
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.routes.api import router as api_router
from app.routes.healthness import router as healthness_router
from app.search.search_engine import SearchEngine
from app.search.source_record_index import SourceRecordIndex
from app.services.authority_organizations.authority_organization_location_service import \
    AuthorityOrganizationLocationService
from app.services.documents.document_service import DocumentService
from app.services.journals.journal_service import JournalService
from app.services.source_records.equivalence_service import EquivalenceService
from app.services.source_records.source_record_service import SourceRecordService
from app.settings.app_env_types import AppEnvTypes
from app.signals import person_created, person_identifiers_updated, source_record_created, \
    person_unchanged, document_updated, source_record_updated, structure_created, \
    structure_updated, document_sources_changed, document_created, \
    document_unchanged, document_deleted, structure_unchanged, structure_deleted, \
    person_deleted, person_identifier_removed, person_updated, publications_to_be_updated, \
    source_journal_created, source_journal_updated, harvesting_state_event_received, \
    harvesting_result_event_received, document_created_from_sources, \
    authority_organisation_state_updated, change_applied, change_failed


class CrisalidIKG(FastAPI):  # pylint: disable=too-many-instance-attributes
    """Main application, routing logic, middlewares and startup/shutdown events"""

    def __init__(self):
        super().__init__()
        settings = get_app_settings()
        self.amqp_interface = AMQPInterface(settings)
        self.search_engine = None
        self.state.es_client = None

        self.include_router(
            api_router, prefix=f"{settings.api_prefix}/{settings.api_version}"
        )

        self.include_router(healthness_router, prefix="/health")

        if settings.app_env != AppEnvTypes.TEST:
            logger.remove()
            logger.add(
                settings.logger_sink,
                level=settings.loguru_level,
                **({"rotation": "100 MB"} if settings.logger_sink != sys.stderr else {}),
            )

        self.add_exception_handler(NotFoundError, not_found_entity_error_handler)
        self.add_exception_handler(ConflictError, conflicting_entity_error_handler)
        self.add_exception_handler(ValidationError, invalid_entity_error_handler)
        self.add_exception_handler(
            ReferenceOwnerNotFoundError,
            not_found_reference_owner_error_handler
        )

        self.add_event_handler("startup", self.setup_graph)
        self.add_event_handler("startup", self.import_openalex_domains)

        if settings.amqp_enabled:
            self.add_event_handler("startup", self.open_rabbitmq_connexion)
            self.add_event_handler("shutdown", self.close_rabbitmq_connexion)

        if settings.es_enabled:
            self.add_event_handler("startup", self.setup_elasticsearch)
            self.add_event_handler("shutdown", self.close_elasticsearch)

        self._register_source_record_events()
        self._register_journal_events()
        self._register_document_events()
        self._register_harvesting_events()
        self._register_person_events()
        self._register_authority_organization_state_events()
        self._register_embedding_events()

    @logger.catch(reraise=True)
    async def setup_graph(self) -> None:  # pragma: no cover
        """Init graph connexion at boot time"""
        logger.info("Setting up graph connexion")
        settings = get_app_settings()
        factory = AbstractDAOFactory().get_dao_factory(settings.graph_db)
        setup = factory.get_setup()
        await setup.run()
        logger.info("Graph connexion has been set up")

    @logger.catch(reraise=True)
    async def import_openalex_domains(self) -> None:  # pragma: no cover
        """Import OpenAlex domains hierarchy at boot time"""
        logger.info("Importing OpenAlex domains hierarchy")
        settings = get_app_settings()
        factory = AbstractDAOFactory().get_dao_factory(settings.graph_db)
        setup = factory.get_domain_setup()
        await setup.run()
        logger.info("OpenAlex domains hierarchy import complete")

    @logger.catch(reraise=True)
    async def setup_elasticsearch(self) -> None:  # pragma: no cover
        """Init elasticsearch connexion at boot time"""
        logger.info("Setting up elasticsearch connexion")
        self.search_engine = SearchEngine()
        try:
            await self.search_engine.setup_elasticsearch()
            self.state.es_client = self.search_engine.es_client
        except Exception as error:
            logger.error(f"Cannot connect to Elasticsearch : {error}")
            raise error
        logger.info("Elasticsearch connexion has been set up")

    def _register_source_record_events(self):
        self.source_record_index = SourceRecordIndex(app_state=self.state)
        source_record_created.connect(self.source_record_index.add_source_record)
        self.equivalence_service = EquivalenceService()
        source_record_created.connect(self.equivalence_service.update_source_record)
        source_record_updated.connect(self.equivalence_service.update_source_record)

    def _register_journal_events(self):
        self.journal_service = JournalService()
        source_journal_created.connect(self.journal_service.link_journal_identifiers)
        source_journal_updated.connect(self.journal_service.link_journal_identifiers)

    def _register_document_events(self):
        self.document_service = DocumentService()
        document_sources_changed.connect(
            self.document_service.update_from_source_records)
        document_created_from_sources.connect(
            self.document_service.create_from_source_records)
        document_updated.connect(self.amqp_interface.dispatch_document_updated)
        document_created.connect(self.amqp_interface.dispatch_document_created)
        document_unchanged.connect(self.amqp_interface.dispatch_document_unchanged)
        document_deleted.connect(self.amqp_interface.dispatch_document_deleted)
        change_applied.connect(self.amqp_interface.dispatch_change_applied)
        change_failed.connect(self.amqp_interface.dispatch_change_failed)

    def _register_harvesting_events(self):
        harvesting_state_event_received.connect(self.amqp_interface.dispatch_harvesting_state_event)
        harvesting_result_event_received.connect(
            self.amqp_interface.dispatch_harvesting_result_event)

    def _register_authority_organization_state_events(self):
        self.authority_organization_location_service = AuthorityOrganizationLocationService()
        authority_organisation_state_updated.connect(
            self.authority_organization_location_service.add_location_from_source_organizations)

    def _register_embedding_events(self):
        if not get_app_settings().embedding_enabled:
            return
        from app.services.embeddings.embedding_service import EmbeddingService  # pylint: disable=import-outside-toplevel
        from app.signals import literal_updated  # pylint: disable=import-outside-toplevel
        self.embedding_service = EmbeddingService()
        literal_updated.connect(self.embedding_service.on_literals_pending)

    @logger.catch(reraise=True)
    async def close_elasticsearch(self) -> None:  # pragma: no cover
        """Close elasticsearch connexion at shutdown"""
        logger.info("Closing elasticsearch connexion")
        await self.search_engine.close_elasticsearch()
        logger.info("Elasticsearch connexion has been closed")

    @logger.catch(reraise=True)
    async def open_rabbitmq_connexion(self, listen: bool = True) -> None:  # pragma: no cover
        """Init AMQP connexion at boot time"""
        try:
            logger.info("Enabling RabbitMQ connexion")
            settings = get_app_settings()
            await self.amqp_interface.connect(listen)
            if listen:
                asyncio.create_task(self.amqp_interface.listen(settings.amqp_people_topic),
                                    name="amqp_people_listener")
                asyncio.create_task(
                    self.amqp_interface.listen(settings.amqp_publications_batch_topic),
                    name="amqp_publications_batch_listener")
                asyncio.create_task(
                    self.amqp_interface.listen(settings.amqp_publications_interactive_topic),
                    name="amqp_publications_interactive_listener")
                asyncio.create_task(self.amqp_interface.listen(settings.amqp_structures_topic),
                                    name="amqp_structures_listener")
                asyncio.create_task(self.amqp_interface.listen(settings.amqp_projects_topic),
                                    name="amqp_projects_listener")
                asyncio.create_task(
                    self.amqp_interface.listen(settings.amqp_user_actions_interactive_topic),
                    name="amqp_user_actions_listener")
                asyncio.create_task(
                    self.amqp_interface.listen(settings.amqp_harvesting_events_batch_topic),
                    name="amqp_harvesting_events_batch_listener")
                asyncio.create_task(
                    self.amqp_interface.listen(settings.amqp_harvesting_events_interactive_topic),
                    name="amqp_harvesting_events_interactive_listener")
            logger.info("RabbitMQ connexion has been enabled")
        except AMQPConnectionError as error:
            logger.error(
                f"Cannot connect to RabbitMQ : AMQPConnectionError, will retry in 1 second : "
                f"{error}"
            )
            await asyncio.sleep(1)
            await self.open_rabbitmq_connexion(listen)
        except Exception as error:
            logger.error("Cannot connect to RabbitMQ : Unknown error, will not retry")
            raise error

    def _register_person_events(self):
        publications_to_be_updated.connect(self.amqp_interface.fetch_publications)
        person_created.connect(self.amqp_interface.dispatch_person_created)
        person_updated.connect(self.amqp_interface.dispatch_person_updated)
        person_unchanged.connect(self.amqp_interface.dispatch_person_unchanged)
        person_deleted.connect(self.amqp_interface.dispatch_person_deleted)
        person_identifiers_updated.connect(self.amqp_interface.dispatch_person_updated)
        self.source_record_service = SourceRecordService()
        person_identifier_removed.connect(
            self.source_record_service.cleanup_harvested_data_for_identifier)
        structure_created.connect(self.amqp_interface.dispatch_structure_created)
        structure_updated.connect(self.amqp_interface.dispatch_structure_updated)
        structure_unchanged.connect(self.amqp_interface.dispatch_structure_unchanged)
        structure_deleted.connect(self.amqp_interface.dispatch_structure_deleted)

    async def close_rabbitmq_connexion(self) -> None:  # pragma: no cover
        """Handle last tasks before shutdown"""
        logger.info("Closing RabbitMQ connexion")
        await self.amqp_interface.stop_listening()
        logger.info("RabbitMQ connexion has been closed")

    async def cli_startup(self):
        """
        Trigger all registered startup events programmatically.
        """
        settings = get_app_settings()
        await self.setup_graph()
        if settings.amqp_enabled:
            await self.open_rabbitmq_connexion(listen=False)
        if settings.es_enabled:
            await self.setup_elasticsearch

    async def cli_shutdown(self):
        """
        Trigger all registered shutdown events programmatically.
        """
        settings = get_app_settings()
        if settings.es_enabled:
            await self.close_elasticsearch()
        if settings.amqp_enabled:
            await self.close_rabbitmq_connexion()
