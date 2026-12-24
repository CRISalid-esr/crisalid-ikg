from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Callable, Optional

from loguru import logger

from app.config import get_app_settings
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.neo4j.authority_organization_dao import AuthorityOrganizationDAO
from app.models.authority_organization_state import AuthorityOrganizationState
from app.services.documents.document_service import DocumentService


@dataclass
class SharedAuthorityStateRepairReport:  # pylint: disable=too-many-instance-attributes
    """
    Outcome of a repair of the authority organization state shared by organisations
    without identifiers.
    """
    state_uid: Optional[str] = None
    state_name: Optional[str] = None
    already_set_aside: bool = False
    contribution_count: int = 0
    document_uids: list[str] = field(default_factory=list)
    foreign_relations: dict[str, int] = field(default_factory=dict)
    recomputed: int = 0
    failed_document_uids: list[str] = field(default_factory=list)
    unlinked: int = 0
    remaining_relations: dict[str, int] = field(default_factory=dict)
    deleted: bool = False
    ambiguous_state_uids: list[str] = field(default_factory=list)

    @property
    def incomplete(self) -> bool:
        """True when documents failed: the state and its links were kept for the next run"""
        return bool(self.failed_document_uids)

    @property
    def nothing_to_repair(self) -> bool:
        """True when no shared state was found"""
        return self.state_uid is None and not self.ambiguous_state_uids


class SharedAuthorityStateRepairService:
    """
    Repair graphs where organisations without identifiers were merged into one authority
    organization state, because their states were all keyed by the signature of an empty
    identifier set:

    1. find the shared state (or the one set aside by an interrupted run)
    2. set it aside, so that no resolution can match it again
    3. fully recompute every document with a contribution affiliated to it
    4. if every recompute succeeded, delete the affiliation statements still pointing to it
       (otherwise stop: the next run recomputes the failed documents again)
    5. delete it if nothing else is linked to it
    """

    def __init__(self, document_service: Optional[DocumentService] = None):
        self.document_service = document_service or DocumentService()

    async def repair(self, dry_run: bool = False, batch_size: int = 10,
                     progress: Optional[Callable[[str], None]] = None
                     ) -> SharedAuthorityStateRepairReport:
        """
        Repair the shared state.

        :param dry_run: report what would be done without writing anything
        :param batch_size: number of documents recomputed concurrently
        :param progress: callback receiving progress messages
        :return: repair report
        """
        progress = progress or (lambda _: None)
        dao = self._get_authority_org_dao()
        report = SharedAuthorityStateRepairReport()

        states = await dao.find_shared_authority_organization_states()
        if not states:
            return report
        if len(states) > 1:
            report.ambiguous_state_uids = [s["uid"] for s in states]
            return report
        state = states[0]
        report.state_uid = state["uid"]
        report.state_name = ", ".join(state.get("display_names") or []) or None
        report.already_set_aside = state["set_aside"]
        report.contribution_count, report.document_uids = \
            await dao.get_documents_affiliated_to_authority_organization(report.state_uid)
        report.foreign_relations = \
            await dao.count_authority_organization_foreign_relations(report.state_uid)
        if dry_run:
            return report

        if not report.already_set_aside:
            await dao.set_authority_organization_state_aside(report.state_uid)
            progress(f"State {report.state_uid} set aside.")

        await self._recompute_documents(report, batch_size, progress)
        if report.incomplete:
            # the links of the failed documents to the state are how the next run finds them
            report.remaining_relations = \
                await dao.count_authority_organization_foreign_relations(report.state_uid)
            return report

        report.unlinked = \
            await dao.delete_authority_organization_affiliation_statements(report.state_uid)
        report.deleted = \
            await dao.delete_unreferenced_authority_organization_state(report.state_uid)
        if not report.deleted:
            report.remaining_relations = \
                await dao.count_authority_organization_foreign_relations(report.state_uid)
        return report

    async def _recompute_documents(self, report: SharedAuthorityStateRepairReport,
                                   batch_size: int,
                                   progress: Callable[[str], None]) -> None:
        batch_size = max(1, batch_size)
        total = len(report.document_uids)
        for start in range(0, total, batch_size):
            batch = report.document_uids[start:start + batch_size]
            results = await asyncio.gather(
                *(self.document_service.update_from_source_records(None, uid)
                  for uid in batch),
                return_exceptions=True)
            for uid, result in zip(batch, results):
                if isinstance(result, BaseException):
                    logger.error("Shared authority state repair: recompute of document {} "
                                 "failed: {}", uid, result)
                    report.failed_document_uids.append(uid)
                else:
                    report.recomputed += 1
            progress(f"Recomputed {start + len(batch)}/{total} documents "
                     f"({len(report.failed_document_uids)} failed).")

    @staticmethod
    def _get_authority_org_dao() -> AuthorityOrganizationDAO:
        factory = AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db)
        return factory.get_dao(AuthorityOrganizationState)
