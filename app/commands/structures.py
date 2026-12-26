import asyncio
from typing import Optional

import typer

from app.commands import with_app_lifecycle
from app.commands.output import echo_json, echo_table, exit_on_refusal, format_labels
from app.models.lookups.agent_reference import AgentReference
from app.models.organization_types import OrganizationUnitLabel
from app.services.organizations.organization_unit_service import OrganizationUnitService

structure_cli = typer.Typer()


@structure_cli.command()
def find(
    name: Optional[str] = typer.Option(
        None, "--name", help="Part of a long or short label, ignoring case"),
    acronym: Optional[str] = typer.Option(
        None, "--acronym", help="Whole short label, ignoring case"),
    identifier: Optional[str] = typer.Option(
        None, "--identifier", metavar="TYPE:VALUE", help="Identifier, e.g. local:U123"),
    label: Optional[OrganizationUnitLabel] = typer.Option(
        None, "--type", help="Only organisation units with this label"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON instead of a table")
):
    """
    Find organisation units, internal or external, by name, acronym or identifier.
    """

    @with_app_lifecycle
    async def _find():
        service = OrganizationUnitService()
        if reference:
            return await service.find_structures_by_identifier(
                reference.identifier_type, reference.identifier_value, label=label)
        return await service.find_structures_by_label(
            name=name, acronym=acronym, label=label)

    with exit_on_refusal():
        if sum(bool(value and value.strip()) for value in (name, acronym, identifier)) != 1:
            raise ValueError("Give one of --name, --acronym or --identifier")
        reference = AgentReference.from_identifier(identifier) if identifier else None
        structures = asyncio.run(_find())

    if as_json:
        echo_json([structure.model_dump(mode="json") for structure in structures])
        return
    echo_table(["uid", "type", "external", "long labels", "short labels", "identifiers"], [
        [structure.uid, structure.type, "external" if structure.external else "",
         format_labels(structure.long_labels), format_labels(structure.short_labels),
         ", ".join(f"{item.type}:{item.value}" for item in structure.identifiers)]
        for structure in structures])


@structure_cli.command()
def dispatch_event(
    event: str = typer.Argument(..., help="The event to dispatch: created, updated, or unchanged"),
    uid: str = typer.Argument(..., help="The UID of the research structure")
):
    """
    Dispatch a specific event for a research structure.
    :param event: The event to dispatch (created, updated, unchanged)
    :param uid: The UID of the research structure
    """
    if event not in {"created", "updated", "unchanged", "deleted"}:
        typer.echo(f"Unsupported event: {event}")
        return

    @with_app_lifecycle
    async def _dispatch_event(event: str, uid: str):
        service = OrganizationUnitService()
        if event == "created":
            await service.signal_structure_created(uid)
        elif event == "updated":
            await service.signal_structure_updated(uid)
        elif event == "unchanged":
            await service.signal_structure_unchanged(uid)
        elif event == "deleted":
            await service.signal_structure_deleted(uid)
        typer.echo(f"Research structure event '{event}' dispatched for UID {uid}.")

    asyncio.run(_dispatch_event(event, uid))


@structure_cli.command()
def dispatch_all(
    event: str = typer.Argument(..., help="The event to dispatch: created, updated, or unchanged")
):
    """
    Dispatch a specific event for all research structures.
    :param event: The event to dispatch (created, updated, unchanged)
    """
    if event not in {"created", "updated", "unchanged"}:
        typer.echo(f"Unsupported event: {event}")
        return

    @with_app_lifecycle
    async def _dispatch_all(event: str):
        service = OrganizationUnitService()
        try:
            uids = await service.get_all_structure_uids()
            for uid in uids:
                try:
                    if event == "created":
                        await service.signal_structure_created(uid)
                    elif event == "updated":
                        await service.signal_structure_updated(uid)
                    elif event == "unchanged":
                        await service.signal_structure_unchanged(uid)
                    typer.echo(f"Event '{event}' dispatched for UID {uid}.")
                # pylint: disable=broad-except
                except Exception as e:
                    typer.echo(f"Error dispatching event for UID {uid}: {e}")
        # pylint: disable=broad-except
        except Exception as e:
            typer.echo(f"Failed to dispatch events for all research structures: {e}")

    asyncio.run(_dispatch_all(event))
