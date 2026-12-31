import asyncio
from pathlib import Path
from typing import Optional

import typer

from app.commands import with_app_lifecycle
from app.commands.output import exit_on_refusal
from app.models.public_identifiers.public_identifier import PublicIdentifier, PublicIdentifierLabel
from app.services.public_identifiers.public_identifier_service import PublicIdentifierService

public_id_cli = typer.Typer()

_DRY_RUN = typer.Option(False, "--dry-run", help="Print the report and write nothing")


@public_id_cli.command()
def assign(
        label: Optional[PublicIdentifierLabel] = typer.Option(
            None, "--label", help="Only nodes with this label"),
        batch_size: int = typer.Option(
            PublicIdentifierService.DEFAULT_BATCH_SIZE, "--batch-size", min=1,
            help="Number of nodes changed in one transaction"),
        dry_run: bool = _DRY_RUN,
):
    """
    Give a public identifier to every internal node that has none.
    """

    async def _assign(service: PublicIdentifierService) -> None:
        if dry_run:
            _echo_counts(await service.count_missing(label), "to assign (dry run)")
            return
        _echo_counts(await service.assign(label, batch_size), "assigned")
        _echo_reminder()

    _run(_assign)


@public_id_cli.command()
def check():
    """
    Count internal nodes without public identifier; exit with status 1 if there is any.
    """

    async def _check(service: PublicIdentifierService) -> None:
        counts = await service.count_missing()
        _echo_counts(counts, "without public_id")
        if any(counts.values()):
            raise typer.Exit(code=1)

    _run(_check)


@public_id_cli.command("export")
def export_file(
        output: Path = typer.Option(
            ..., "--output", help="File to create. It must not exist."),
):
    """
    Export public identifiers to a CSV file. It is confidential: it links them to local ones.
    """

    async def _export(service: PublicIdentifierService) -> None:
        _echo_counts(await service.export_to_file(output), "exported")
        typer.echo(f"{output} links public identifiers to local ones: keep it confidential.")

    _run(_export)


@public_id_cli.command("import")
def import_file(
        file: Path = typer.Argument(..., help="File written by the export command"),
        replace: bool = typer.Option(
            False, "--replace", help="Overwrite the public identifiers nodes already have"),
        dry_run: bool = _DRY_RUN,
):
    """
    Set the public identifiers of an exported file. Exit with status 1 if any is refused.
    """

    async def _import(service: PublicIdentifierService) -> None:
        report = await service.import_from_file(file, replace=replace, dry_run=dry_run)
        typer.echo(f"{len(report.written)} {'to write (dry run)' if dry_run else 'written'}")
        typer.echo(f"{len(report.unchanged)} already up to date")
        _echo_rows(report.not_found, "not found in the graph")
        _echo_rows(report.external, "refused, external in the graph", err=True)
        _echo_rows(report.conflicts, "refused, with another public_id (see --replace)", err=True)
        if not dry_run:
            _echo_reminder()
        if report.has_refusals:
            raise typer.Exit(code=1)

    _run(_import)


def _run(operation) -> None:
    @with_app_lifecycle
    async def _operation() -> None:
        await operation(PublicIdentifierService())

    with exit_on_refusal():
        asyncio.run(_operation())


def _echo_counts(counts: dict[PublicIdentifierLabel, int], outcome: str) -> None:
    for label, count in counts.items():
        typer.echo(f"{label.value}: {count} {outcome}")


def _echo_rows(rows: list[PublicIdentifier], outcome: str, err: bool = False) -> None:
    if rows:
        typer.echo(f"{len(rows)} {outcome}:", err=err)
    for row in rows:
        typer.echo(f"  {row.label.value} {row.uid}", err=err)


def _echo_reminder() -> None:
    typer.echo("No event was sent. To send the public identifiers to clients, run:\n"
               "  python -m app.cli people dispatch-all updated\n"
               "  python -m app.cli structures dispatch-all updated")
