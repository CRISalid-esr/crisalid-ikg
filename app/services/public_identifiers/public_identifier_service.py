import csv
import os
import re
from pathlib import Path
from typing import cast

from app.config import get_app_settings
from app.graph.generic.abstract_dao_factory import AbstractDAOFactory
from app.graph.neo4j.public_identifier_dao import PublicIdentifierDAO
from app.models.public_identifiers.public_identifier import PublicIdentifier, \
    PublicIdentifierImport, PublicIdentifierLabel


class PublicIdentifierService:
    """
    Service to assign, check, export and import the public identifiers of internal persons
    and organisation units. It sends no event.
    """

    DEFAULT_BATCH_SIZE = 1000

    _HEADER = ["label", "uid", "public_id"]
    _UUID4 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")

    async def count_missing(
            self, label: PublicIdentifierLabel | None = None) -> dict[PublicIdentifierLabel, int]:
        """
        :param label: only count nodes with this label
        :return: number of internal nodes without public identifier, by label
        """
        return {item: await self._get_dao().count_missing(item)
                for item in self._labels(label)}

    async def assign(self, label: PublicIdentifierLabel | None = None,
                     batch_size: int = DEFAULT_BATCH_SIZE) -> dict[PublicIdentifierLabel, int]:
        """
        Give a public identifier to every internal node that has none. Each batch is
        committed separately: after an interruption, run it again.

        :param label: only change nodes with this label
        :param batch_size: number of nodes changed in one transaction
        :return: number of nodes changed, by label
        """
        if batch_size < 1:
            raise ValueError("The batch size must be at least 1")
        counts = {}
        for item in self._labels(label):
            counts[item] = 0
            while changed := await self._get_dao().assign_missing(item, batch_size):
                counts[item] += changed
        return counts

    async def export_to_file(self, path: Path) -> dict[PublicIdentifierLabel, int]:
        """
        Write the public identifiers of internal nodes to a new CSV file that only its owner
        can read, since it links them to local identifiers

        :param path: path of the file, which must not exist
        :return: number of rows written, by label
        """
        rows = []
        for label in PublicIdentifierLabel:
            rows += await self._get_dao().get_all(label)
        rows.sort(key=lambda row: (row.label.value, row.uid))
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as error:
            raise ValueError(f"{path} already exists") from error
        except OSError as error:
            raise ValueError(f"Cannot create {path}: {error.strerror}") from error
        with open(descriptor, "w", encoding="utf8", newline="") as file:
            writer = csv.writer(file, lineterminator="\n")
            writer.writerow(self._HEADER)
            writer.writerows([row.label.value, row.uid, row.public_id] for row in rows)
        return {label: sum(row.label is label for row in rows)
                for label in PublicIdentifierLabel}

    async def import_from_file(self, path: Path, replace: bool = False,
                               dry_run: bool = False) -> PublicIdentifierImport:
        """
        Set the public identifiers of an exported file, all together or not at all

        :param path: path of the file
        :param replace: overwrite different existing values
        :param dry_run: write nothing
        :return: what is done, or would be done, with each row
        """
        return await self._get_dao().import_all(
            self._read_file(path), replace=replace, dry_run=dry_run)

    @classmethod
    def _read_file(cls, path: Path) -> list[PublicIdentifier]:
        """
        Read and validate a whole file

        :raises ValueError: naming every faulty line
        """
        lines: list[tuple[int, list[str]]] = []
        try:
            with open(path, encoding="utf8", newline="") as file:
                reader = csv.reader(file, strict=True)
                header = next(reader, None)
                for cells in reader:
                    if cells:
                        lines.append((reader.line_num, cells))
        except OSError as error:
            raise ValueError(f"Cannot read {path}: {error.strerror}") from error
        except (csv.Error, UnicodeDecodeError) as error:
            raise ValueError(f"{path} is not a valid CSV file: {error}") from error
        if header != cls._HEADER:
            raise ValueError(f"{path}: line 1 must be {','.join(cls._HEADER)}")

        errors = [f"line {number}: {reason}" for number, cells in lines
                  if (reason := cls._find_error(cells))]
        errors += cls._find_duplicates(lines, "uid", 1)
        errors += cls._find_duplicates(lines, "public_id", 2)
        if errors:
            raise ValueError("\n".join([f"{path} is refused, nothing was imported", *errors]))
        return [PublicIdentifier(label=label, uid=uid, public_id=public_id)
                for _, (label, uid, public_id) in lines]

    @classmethod
    def _find_error(cls, cells: list[str]) -> str | None:
        if len(cells) != len(cls._HEADER):
            return f"{len(cls._HEADER)} values expected, {len(cells)} found"
        missing = [name for name, value in zip(cls._HEADER, cells) if not value.strip()]
        if missing:
            return f"missing {', '.join(missing)}"
        label, _, public_id = cells
        if label not in [item.value for item in PublicIdentifierLabel]:
            return f"unknown label {label!r}"
        if not cls._UUID4.fullmatch(public_id):
            return f"{public_id!r} is not a lowercase UUID version 4"
        return None

    @classmethod
    def _find_duplicates(cls, lines: list[tuple[int, list[str]]], name: str,
                         column: int) -> list[str]:
        numbers: dict[tuple[str, str], list[int]] = {}
        for number, cells in lines:
            if len(cells) == len(cls._HEADER) and cells[column].strip():
                numbers.setdefault((cells[0], cells[column]), []).append(number)
        return [f"lines {', '.join(map(str, found))}: same {name} {value!r} for {label}"
                for (label, value), found in numbers.items() if len(found) > 1]

    @staticmethod
    def _labels(label: PublicIdentifierLabel | None) -> list[PublicIdentifierLabel]:
        return [label] if label else list(PublicIdentifierLabel)

    @staticmethod
    def _get_dao() -> PublicIdentifierDAO:
        factory = AbstractDAOFactory().get_dao_factory(get_app_settings().graph_db)
        return cast(PublicIdentifierDAO, factory.get_dao(PublicIdentifier))
