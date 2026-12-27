import asyncio
from datetime import date, datetime
from typing import Any, List, Optional

import typer

from app.commands import with_app_lifecycle
from app.commands.output import echo_json, echo_table, exit_on_refusal, format_labels
from app.errors.responsibility_error import ResponsibilityEventError
from app.graph.generic.dao import DAO
from app.models.lookups.agent_reference import AgentReference
from app.models.literal import Literal
from app.models.organization_types import OrganizationUnitLabel
from app.models.lookups.responsibility_criteria import ResponsibilityCriteria
from app.models.responsibilities import Responsibility, ResponsibilityUpdate
from app.models.responsibility_positions import GenericPositionCode, PositionCategory, \
    ResponsibilityPosition
from app.services.responsibilities.responsibility_service import ResponsibilityService

CLI_SOURCE = "cli"
DATE_FORMATS = ["%Y-%m-%d"]

responsibility_cli = typer.Typer()
position_cli = typer.Typer()
responsibility_cli.add_typer(
    position_cli, name="positions", help="Positions a responsibility may refer to.")

_PERSON_UID = typer.Option(None, "--person-uid", help="UID of the person")
_PERSON_IDENTIFIER = typer.Option(
    None, "--person-identifier", metavar="TYPE:VALUE",
    help="Identifier of the person, e.g. orcid:0000-0002-1825-0097")
_ORGANIZATION_UID = typer.Option(
    None, "--organization-uid", help="UID of the organisation unit")
_ORGANIZATION_IDENTIFIER = typer.Option(
    None, "--organization-identifier", metavar="TYPE:VALUE",
    help="Identifier of the organisation unit, e.g. local:U123")
_LABELS = typer.Option(
    None, "--label", metavar="LANG:TEXT",
    help="One-off label, which takes precedence over those of the position. Repeatable.")
_JSON = typer.Option(False, "--json", help="Print JSON instead of a table")


@responsibility_cli.command()
def create(  # pylint: disable=unknown-option-value, too-many-arguments, too-many-positional-arguments
        person_uid: Optional[str] = _PERSON_UID,
        person_identifier: Optional[str] = _PERSON_IDENTIFIER,
        organization_uid: Optional[str] = _ORGANIZATION_UID,
        organization_identifier: Optional[str] = _ORGANIZATION_IDENTIFIER,
        position: str = typer.Option(
            ..., "--position", help="Code of the position, e.g. P10 or P10/VP_RECHERCHE"),
        start: Optional[datetime] = typer.Option(
            None, "--start", formats=DATE_FORMATS, help="First day"),
        end: Optional[datetime] = typer.Option(
            None, "--end", formats=DATE_FORMATS, help="Last day (inclusive)"),
        label: Optional[List[str]] = _LABELS,
):
    """
    Create a responsibility and print its UID.
    """
    with exit_on_refusal():
        person = _reference("person", person_uid, person_identifier)
        organization = _reference("organization", organization_uid, organization_identifier)
        if person is None or organization is None:
            raise ValueError("Both a person and an organisation are required")
        labels = _parse_labels(label)

    async def _create(service: ResponsibilityService) -> None:
        responsibility = await service.create(
            person=person, organization=organization, position_code=position,
            source=CLI_SOURCE, start_date=_to_date(start), end_date=_to_date(end),
            labels=labels)
        typer.echo(responsibility.uid)

    _run(_create)


@responsibility_cli.command()
def update(  # pylint: disable=unknown-option-value, too-many-arguments, too-many-positional-arguments
        uid: str = typer.Argument(..., help="UID of the responsibility"),
        position: Optional[str] = typer.Option(
            None, "--position", help="Code of the new position"),
        start: Optional[datetime] = typer.Option(
            None, "--start", formats=DATE_FORMATS, help="First day"),
        clear_start: bool = typer.Option(False, "--clear-start", help="Remove the first day"),
        end: Optional[datetime] = typer.Option(
            None, "--end", formats=DATE_FORMATS, help="Last day (inclusive)"),
        clear_end: bool = typer.Option(False, "--clear-end", help="Remove the last day"),
        label: Optional[List[str]] = _LABELS,
        remove_label: Optional[List[str]] = typer.Option(
            None, "--remove-label", metavar="LANG",
            help="Remove the one-off label in this language. Repeatable."),
):
    """
    Change the position, dates or labels of a responsibility. Close a mandate with --end.
    """
    with exit_on_refusal():
        _refuse_both("--start", start is not None, "--clear-start", clear_start)
        _refuse_both("--end", end is not None, "--clear-end", clear_end)
        changes: dict[str, Any] = {}
        if position is not None:
            changes["position_code"] = position
        if start is not None or clear_start:
            changes["start_date"] = _to_date(start)
        if end is not None or clear_end:
            changes["end_date"] = _to_date(end)
        if label:
            changes["labels"] = _parse_labels(label)
        if remove_label:
            changes["removed_label_languages"] = remove_label
        if not changes:
            raise ValueError("Nothing to change: give at least one option")

    async def _update(service: ResponsibilityService) -> None:
        await service.update(uid, ResponsibilityUpdate(**changes))
        typer.echo(f"Responsibility {uid} updated.")

    _run(_update)


@responsibility_cli.command()
def delete(uid: str = typer.Argument(..., help="UID of the responsibility")):
    """
    Delete a responsibility created by mistake. To close a mandate, use update --end.
    """

    async def _delete(service: ResponsibilityService) -> None:
        await service.delete(uid)
        typer.echo(f"Responsibility {uid} deleted.")

    _run(_delete)


@responsibility_cli.command()
def show(
        uid: str = typer.Argument(..., help="UID of the responsibility"),
        as_json: bool = _JSON,
):
    """
    Show a responsibility.
    """

    async def _show(service: ResponsibilityService) -> None:
        responsibility = await service.get(uid)
        content = _to_json(responsibility)
        if as_json:
            echo_json(content)
            return
        position = responsibility.position
        echo_table(["field", "value"], [
            ["uid", responsibility.uid],
            ["person", f"{responsibility.person.uid} ({responsibility.person.display_name})"],
            ["organisation", f"{responsibility.organization.uid} "
                             f"({format_labels(responsibility.organization.long_labels)})"],
            ["position", f"{position.code} ({format_labels(position.labels)})"],
            ["category", position.category.value],
            ["start", responsibility.start_date],
            ["end", responsibility.end_date],
            ["labels", format_labels(responsibility.labels)],
            ["source", responsibility.source],
            ["created", content["created_at"]],
            ["updated", content["updated_at"]],
        ])

    _run(_show)


@responsibility_cli.command("list")
def list_responsibilities(  # pylint: disable=unknown-option-value, too-many-arguments, too-many-positional-arguments, too-many-locals
        person_uid: Optional[str] = _PERSON_UID,
        person_identifier: Optional[str] = _PERSON_IDENTIFIER,
        organization_uid: Optional[str] = _ORGANIZATION_UID,
        organization_identifier: Optional[str] = _ORGANIZATION_IDENTIFIER,
        organization_type: Optional[OrganizationUnitLabel] = typer.Option(
            None, "--organization-type", help="Label of the organisation unit"),
        position: Optional[str] = typer.Option(
            None, "--position", help="Exact code of the position"),
        generic_code: Optional[GenericPositionCode] = typer.Option(
            None, "--generic-code", help="Generic code, including its local positions"),
        category: Optional[PositionCategory] = typer.Option(
            None, "--category", help="Category of the position"),
        current: bool = typer.Option(
            False, "--current", help="Only responsibilities current today"),
        at: Optional[datetime] = typer.Option(
            None, "--at", formats=DATE_FORMATS,
            help="Only responsibilities current at this date"),
        as_json: bool = _JSON,
):
    """
    List responsibilities. Options are combined with AND.
    """
    with exit_on_refusal():
        _refuse_both("--current", current, "--at", at is not None)
        person = _reference("person", person_uid, person_identifier)
        organization = _reference("organization", organization_uid, organization_identifier)

    async def _list(service: ResponsibilityService) -> None:
        criteria = ResponsibilityCriteria(
            organization_label=organization_type,
            position_code=position,
            generic_code=generic_code,
            category=category,
            at=date.today() if current else _to_date(at),
        )
        if person:
            criteria.person_uid = (
                await service.resolve_person(person, allow_external=True)).uid
        if organization:
            criteria.organization_uid = (
                await service.resolve_organization(organization, allow_external=True)).uid
        responsibilities = await service.search(criteria)
        if as_json:
            echo_json([_to_json(responsibility) for responsibility in responsibilities])
            return
        echo_table(
            ["uid", "person", "name", "organisation", "position", "label", "start", "end",
             "source"],
            [[
                responsibility.uid,
                responsibility.person.uid,
                responsibility.person.display_name,
                responsibility.organization.uid,
                responsibility.position.code,
                format_labels(responsibility.labels or responsibility.position.labels),
                responsibility.start_date,
                responsibility.end_date,
                responsibility.source,
            ] for responsibility in responsibilities])

    _run(_list)


@position_cli.command("list")
def list_positions(as_json: bool = _JSON):
    """
    List the positions of the graph with their labels.
    """

    async def _list_positions(service: ResponsibilityService) -> None:
        positions = await service.get_positions()
        if as_json:
            echo_json([_position_to_json(position) for position in positions])
            return
        echo_table(["code", "category", "labels"], [
            [position.code, position.category.value, format_labels(position.labels)]
            for position in positions])

    _run(_list_positions)


@position_cli.command("refresh")
def refresh_positions():
    """
    Apply the configuration to the graph: create missing positions, align labels.
    """

    async def _refresh_positions(service: ResponsibilityService) -> None:
        statuses = await service.refresh_positions()
        for code, status in statuses.items():
            if status is DAO.Status.CREATED:
                typer.echo(f"{code} created")
            elif status is DAO.Status.UPDATED:
                typer.echo(f"{code} changed")
        if all(status is DAO.Status.UNCHANGED for status in statuses.values()):
            typer.echo("Positions already match the configuration.")

    _run(_refresh_positions)


def _run(operation) -> None:
    """
    Run an operation of the service within the application lifecycle; if it is refused or
    if its events are not sent, print the reason and exit with a non-zero status
    """

    @with_app_lifecycle
    async def _operation() -> None:
        await operation(ResponsibilityService())

    with exit_on_refusal():
        try:
            asyncio.run(_operation())
        except ResponsibilityEventError as error:
            typer.echo(f"Error: {error}", err=True)
            raise typer.Exit(code=2) from error


def _reference(name: str, uid: str | None, identifier: str | None) -> AgentReference | None:
    _refuse_both(f"--{name}-uid", uid is not None,
                 f"--{name}-identifier", identifier is not None)
    if uid is not None:
        if not uid.strip():
            raise ValueError(f"--{name}-uid is empty")
        return AgentReference(uid=uid)
    return AgentReference.from_identifier(identifier) if identifier is not None else None


def _refuse_both(first: str, first_given: bool, second: str, second_given: bool) -> None:
    if first_given and second_given:
        raise ValueError(f"{first} and {second} are exclusive")


def _parse_labels(labels: list[str] | None) -> list[Literal]:
    parsed = []
    for label in labels or []:
        language, separator, text = label.partition(":")
        if not (separator and language.strip() and text.strip()):
            raise ValueError(f"Invalid label {label!r}: expected LANG:TEXT")
        parsed.append(Literal(value=text.strip(), language=language.strip()))
    return parsed


def _to_date(value: datetime | None) -> date | None:
    return value.date() if value else None


def _to_json(responsibility: Responsibility) -> dict[str, Any]:
    return responsibility.model_dump(mode="json") | {
        "position": _position_to_json(responsibility.position)}


def _position_to_json(position: ResponsibilityPosition) -> dict[str, Any]:
    return {"code": position.code, "category": position.category.value} \
        | position.model_dump(mode="json")
