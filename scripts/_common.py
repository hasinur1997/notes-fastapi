"""Shared helpers for the command-line scripts."""
import asyncio
import sys
from collections.abc import Awaitable, Callable


def run(main: Callable[[], Awaitable[int | None]]) -> None:
    """Runs an async script entry point and exits with its return code."""
    from app.core import db

    async def wrapper() -> int:
        try:
            return await main() or 0
        finally:
            await db.engine.dispose()

    sys.exit(asyncio.run(wrapper()))
