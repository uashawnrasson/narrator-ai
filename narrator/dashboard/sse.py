"""SSE event broadcasting."""

from __future__ import annotations

import asyncio
import json
from typing import AsyncGenerator


class SSEBroadcaster:
    def __init__(self) -> None:
        self._subscribers: list[asyncio.Queue] = []

    async def subscribe(self) -> AsyncGenerator[str, None]:
        queue: asyncio.Queue = asyncio.Queue()
        self._subscribers.append(queue)
        try:
            while True:
                data = await queue.get()
                yield data
        finally:
            self._subscribers.remove(queue)

    async def publish(self, event: str, data: dict) -> None:
        message = f"event: {event}\ndata: {json.dumps(data)}\n\n"
        for queue in self._subscribers:
            await queue.put(message)


broadcaster = SSEBroadcaster()
