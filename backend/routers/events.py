"""Single-channel SSE task event stream router."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter
from fastapi.responses import StreamingResponse


def create_events_router(tasks: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/events")
    async def api_events():
        queue = tasks.events.subscribe()

        async def event_stream():
            try:
                yield "event: connected\ndata: {}\n\n"
                while True:
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=15.0)
                        payload = json.dumps(item, ensure_ascii=False)
                        yield f"event: task\ndata: {payload}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                tasks.events.unsubscribe(queue)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return router
