import json
import os
from datetime import UTC, datetime
from threading import Lock
from typing import Protocol

import urllib3
from fastapi import FastAPI, Header, Request, status
from fastapi.exceptions import HTTPException
from fastapi.responses import FileResponse

from .logger import log

lock = Lock()
WEBHOOK_EVENTS = "webhook_events"
WEBHOOK_POOL = "webhook_pool"
WEBHOOK_MEDIA_DIR = "webhook_media_dir"


class HTTPServer(Protocol):
    app: FastAPI


def _media_urls(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "resultUrls" and isinstance(child, list):
                yield from (item for item in child if isinstance(item, str))
            elif key.endswith("url") and isinstance(child, str):
                yield child
            else:
                yield from _media_urls(child)
    elif isinstance(value, list):
        for child in value:
            yield from _media_urls(child)


def mount(server: HTTPServer, prefix: str = ''):
    app: FastAPI = server.app
    if not hasattr(app.state, WEBHOOK_EVENTS):
        setattr(app.state, WEBHOOK_EVENTS, [])
    if not hasattr(app.state, WEBHOOK_POOL):
        setattr(app.state, WEBHOOK_POOL, urllib3.PoolManager())
    if not hasattr(app.state, WEBHOOK_MEDIA_DIR):
        setattr(app.state, WEBHOOK_MEDIA_DIR, os.environ.get("WEBHOOK_MEDIA_DIR", "media"))

    @app.get("/", response_description="root", response_model=str)
    async def get_root(request: Request):
        log.debug(f'GET(endpoint=/root request={request})')
        return "echonos.ai private server"

    @app.get(f"{prefix}/ping", response_description="server ping", response_model=str)
    async def get_ping(message: str = Header(None)):
        log.debug(f'GET(endpoint={prefix}/ping) msg="{message}"')
        return f"pong: {message}"


    @app.get(f"{prefix}/samples", response_description="list sample media", response_model=list[str])
    async def list_samples():
        log.debug(f'GET(endpoint={prefix}/samples)')
        samples_dir = 'samples'
        if not os.path.exists(samples_dir) or not os.path.isdir(samples_dir):
            return []
        return [f for f in os.listdir(samples_dir) if os.path.isfile(os.path.join(samples_dir, f))]

    @app.get(f"{prefix}/samples/" + "{filename}", response_description="get sample media", response_class=FileResponse)
    async def get_samples(filename: str):
        log.debug(f'GET(endpoint={prefix}/samples/ filename={filename})')
        safe = "".join(c for c in filename if c.isalnum() or c in (' ', '.', '_', '-')).strip()
        safe = os.path.join('samples', safe)
        if not os.path.exists(safe) or not os.path.isfile(safe):
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(safe)

    @app.post(
        f"{prefix}/webhook",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=dict,
        response_description="webhook accepted",
    )
    async def post_webhook(payload: dict, request: Request):
        # saved_media = _save_media(app, provider, str(request_id or "unknown"), payload)
        headers = dict(request.headers)
        event = {
            "received_at": datetime.now(UTC).isoformat(),
            "headers": headers,
            "payload": payload,
        }
        with lock:
            getattr(app.state, WEBHOOK_EVENTS).append(event)
        _headers = json.dumps(headers, indent=2) if isinstance(headers, (dict, list)) else headers
        _payload = json.dumps(payload, indent=2) if isinstance(payload, (dict, list)) else payload

        # kie signature: nested shapes vary by provider; an odd webhook body must not 500
        _data = payload.get('data')
        _result_json = {}
        if isinstance(_data, dict):
            _raw_result = _data.get('resultJson')
            if isinstance(_raw_result, str) and _raw_result:
                try:
                    _parsed_result = json.loads(_raw_result)
                except json.JSONDecodeError:
                    _parsed_result = {}
                if isinstance(_parsed_result, dict):
                    _result_json = _parsed_result
        _urls = _result_json.get('resultUrls', [])

        log.info(f"Webhook(headers={_headers})")
        log.info(f"Webhook(payload={_payload})")
        log.info(f"Webhook(urls={_urls})")
        return { "accepted": True }
