"""
Input and output helpers shared by commands that search and list
"""
import json
from contextlib import contextmanager
from typing import Any, Iterator, Sequence

import typer

from app.models.literal import Literal


@contextmanager
def exit_on_refusal() -> Iterator[None]:
    """
    Print the reason of a refused operation on the standard error, and exit with status 1.
    Services refuse operations with a ValueError, or one of its subclasses.
    """
    try:
        yield
    except ValueError as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(code=1) from error


def echo_json(rows: Any) -> None:
    """
    :param rows: JSON serializable content
    """
    typer.echo(json.dumps(rows, ensure_ascii=False, indent=2))


def echo_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
    """
    Print rows as aligned columns, never truncated, so that uids can be copied

    :param headers: column headers
    :param rows: cells, one sequence per row
    """
    if not rows:
        typer.echo("No result.")
        return
    lines = [list(headers)] + [["" if cell is None else str(cell) for cell in row]
                               for row in rows]
    widths = [max(len(line[index]) for line in lines) for index in range(len(headers))]
    lines.insert(1, ["-" * width for width in widths])
    for line in lines:
        typer.echo("  ".join(
            cell.ljust(width) for cell, width in zip(line, widths)).rstrip())


def format_labels(labels: Sequence[Literal]) -> str:
    """
    :param labels: labels in several languages
    :return: the labels on one line, with their languages
    """
    return ", ".join(f"{label.value} [{label.language}]"
                     for label in sorted(labels, key=lambda item: (item.language, item.value)))
