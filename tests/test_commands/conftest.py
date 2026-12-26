import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from click.testing import Result
from typer.testing import CliRunner

# app.commands creates the application when it is imported. With a mock, tests of commands
# neither open connexions nor register signal handlers for the rest of the test session.
with patch("app.crisalid_ikg.CrisalidIKG"):
    from app import commands
    from app.cli import cli


@pytest.fixture(name="run_cli")
def fixture_run_cli():
    """
    Function that runs a command line. Commands start their own event loop, hence the thread.
    """
    commands.ikg.cli_startup = AsyncMock()
    commands.ikg.cli_shutdown = AsyncMock()

    async def _run(*args: str) -> Result:
        return await asyncio.to_thread(
            CliRunner(mix_stderr=False).invoke, cli, list(args))

    return _run
