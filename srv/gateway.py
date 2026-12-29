"""HTTP gateway exposing the `cli` provider adapters as a Cloud Run service.

Every Echonos caller (backend Cloud Functions, the Next.js API routes) talks to
media providers through this service instead of holding provider keys itself.
Authentication is Cloud Run IAM: the service is deployed private and callers
send a Google-signed ID token, so no request reaching this code is anonymous.

Endpoints (JSON in, JSON out):
    GET  /health
    POST /v1/submit        blocking: submit, poll, return the result
    POST /v1/submit_async  queue with a webhook, return request_id
    POST /v1/status        status, plus the result once completed
    POST /v1/cancel
    POST /v1/upload        raw bytes body -> {"url": ...} (fal CDN)

JSON bodies name the target in `provider` and carry the provider payload
verbatim in `input` (workflow "raw"), so callers keep full control of
model-specific fields such as `image_urls`. `upload` has a raw-bytes body, so
it takes the provider as a `?provider=` query parameter instead.

Keys: `{PROVIDER}_KEYS` (comma-separated) or `{PROVIDER}_KEY`/`{PROVIDER}_API_KEY`.
Each logical request is pinned to ONE key, because fal queue status/result/
cancel only succeed with the key that submitted. Responses carry an opaque
`key_ref` so callers can route follow-up calls back to that key; without it,
follow-ups try every key.

Named key pools: a body may set `key_pool` (e.g. "paradise") to bill a request
to a dedicated account instead of the provider's default pool. The pool's keys
come from `{PROVIDER}_KEYS_{POOL}` (e.g. FAL_KEYS_PARADISE). A named pool never
falls back to the default pool: with no keys configured it returns 503, so a
request meant for a dedicated account can never bill the shared one. Follow-ups
must send the same `key_pool` as the submit. Responses echo `key_pool` (null for
the default pool) so callers can check that the gateway honoured it.

PixVerse: `model` names the workflow (`c1/image-to-video`, `c1/transition`,
`c1/reference-to-video`); see cli/pixverse.py for the `input` URL conveniences.
PixVerse calls back a webhook registered in its console, not a per-request URL,
so `submit_async` sends the pool's `PIXVERSE_WEBHOOK_ID` (named pool:
`PIXVERSE_WEBHOOK_ID_{POOL}`, again with no fallback) unless `input` carries a
`webhook_id`; the body's `webhook` URL is still required but not sent.
"""

from __future__ import annotations

import hashlib
import logging
import os
import random
import re
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any

from anyio import to_thread
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from cli.core import (
    RAW_WORKFLOW,
    CapabilityError,
    ClientConfig,
    HttpProviderError,
    ProviderError,
    Response,
)
from cli.fal import Fal
from cli.kie import Kie
from cli.pixverse import Pixverse
from cli.vidlab import Vidlab

from .logger import log

# srv.logger only attaches rich handlers when init() runs (the CLI/test server
# path). On Cloud Run, plain stdout lines are what Cloud Logging ingests.
if not log.handlers and not logging.getLogger().handlers:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(levelname)s %(name)s %(message)s")
log.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


def _json_safe(value: Any) -> Any:
    """json.dumps cannot serialize bytes; non-JSON provider bodies arrive as raw bytes."""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value

# Adding a provider is an entry here plus its `{PROVIDER}_KEYS` secret in
# deploy/deploy_gateway.sh — the adapters already share one interface.
PROVIDERS: dict[str, type] = {"fal": Fal, "kie": Kie, "pixverse": Pixverse, "vidlab": Vidlab}
# fal addresses status/cancel by app as well as request id; the other adapters
# take the request id alone.
_MODEL_SCOPED_FOLLOW_UPS = {"fal"}
# Adapters with no `headers` keyword; any other keyword lands in their payload.
_NO_HEADER_PROVIDERS = {"pixverse"}

# Account-level failures: the KEY is dead (locked, out of balance, revoked),
# not the request. Mirrors Echonos-Backend pipeline_utils/fal_keys.py.
_KEY_ERROR_MARKERS = ("user is locked", "exhausted balance", "unauthorized", "forbidden")
# Status codes meaning "this key cannot see that request" on follow-up calls.
_WRONG_KEY_STATUSES = {401, 403, 404}
_BAD_KEY_TTL_SEC = float(os.environ.get("BAD_KEY_TTL_SEC", "600"))

CONFIG = ClientConfig(
    poll_timeout=float(os.environ.get("POLL_TIMEOUT_SEC", "600")),
    poll_interval=float(os.environ.get("POLL_INTERVAL_SEC", "1")),
    max_records=int(os.environ.get("MAX_STATS_RECORDS", "5000")),
)
# Blocking submits hold a worker thread while polling, so the pool must cover
# the Cloud Run --concurrency setting or requests queue inside the container.
THREAD_LIMIT = int(os.environ.get("THREAD_LIMIT", "80"))


class GatewayError(Exception):
    def __init__(self, status_code: int, message: str, **extra: Any):
        super().__init__(message)
        self.status_code = status_code
        self.extra = extra


def key_ref(key: str) -> str:
    """Stable, non-reversible identifier for a key (safe to store and log)."""
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def is_key_error(error: Exception) -> bool:
    # 401 bad key; 402 out of balance (PixVerse ErrCode 500090, cli/pixverse.py).
    if isinstance(error, HttpProviderError) and error.status_code in (401, 402):
        return True
    message = str(error).lower()
    return any(marker in message for marker in _KEY_ERROR_MARKERS)


_POOL_NAME = re.compile(r"^[a-z0-9_]{1,32}$")


class KeyPool:
    """Configured keys for one provider (optionally a named pool), with temporary bad-key quarantine."""

    def __init__(self, provider: str, keys: list[str], name: str | None = None):
        self.provider = provider
        self.name = name
        self.keys = keys
        self._bad: dict[str, float] = {}
        self._adapters: dict[str, Any] = {}
        self._lock = threading.Lock()

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.name}" if self.name else self.provider

    @classmethod
    def from_env(cls, provider: str, name: str | None = None) -> KeyPool:
        prefix = provider.upper()
        if name:
            # Named pools read exactly one variable; the default pool's
            # variables are never consulted (no fallback to shared keys).
            raw = os.environ.get(f"{prefix}_KEYS_{name.upper()}") or ""
        else:
            raw = (
                os.environ.get(f"{prefix}_KEYS")
                or os.environ.get(f"{prefix}_KEY")
                or os.environ.get(f"{prefix}_API_KEY")
                or ""
            )
        return cls(provider, [k.strip() for k in raw.split(",") if k.strip()], name)

    def adapter(self, key: str) -> Any:
        """One long-lived adapter per key, so each carries exactly one key."""
        with self._lock:
            if key not in self._adapters:
                self._adapters[key] = PROVIDERS[self.provider](api_key=key, config=CONFIG)
            return self._adapters[key]

    def healthy(self) -> list[str]:
        if not self.keys:
            raise GatewayError(503, f"no {self.label} keys configured")
        now = time.monotonic()
        with self._lock:
            healthy = [k for k in self.keys if now - self._bad.get(k, -_BAD_KEY_TTL_SEC) >= _BAD_KEY_TTL_SEC]
        # Every key quarantined: retry them all rather than hard-failing, so a
        # topped-up account recovers without a redeploy.
        return healthy or list(self.keys)

    def mark_bad(self, key: str) -> None:
        with self._lock:
            self._bad[key] = time.monotonic()
        log.error(f"KeyPool(pool={self.label} key_ref={key_ref(key)} quarantined={_BAD_KEY_TTL_SEC}s)")

    def ordered_for(self, ref: str | None) -> list[str]:
        """All keys, the one matching `ref` first."""
        return sorted(self.keys, key=lambda k: key_ref(k) != ref)


_pools: dict[tuple[str, str | None], KeyPool] = {}
_pools_lock = threading.Lock()


def pool_for(provider: str, key_pool: str | None = None) -> KeyPool:
    provider = provider.lower()
    if provider not in PROVIDERS:
        raise GatewayError(404, f"unsupported provider: {provider}")
    if key_pool is not None and not _POOL_NAME.match(key_pool):
        raise GatewayError(400, f"invalid key_pool: {key_pool!r} (expected [a-z0-9_]{{1,32}})")
    with _pools_lock:
        if (provider, key_pool) not in _pools:
            _pools[(provider, key_pool)] = KeyPool.from_env(provider, key_pool)
        return _pools[(provider, key_pool)]


def named_pools() -> dict[str, int]:
    """Named pools configured in the environment, as {"provider:pool": key count}."""
    found: dict[str, int] = {}
    for provider in PROVIDERS:
        prefix = f"{provider.upper()}_KEYS_"
        for var in os.environ:
            name = var[len(prefix):].lower() if var.startswith(prefix) else ""
            if _POOL_NAME.match(name):
                found[f"{provider}:{name}"] = len(pool_for(provider, name).keys)
    return found


def serialize(pool: KeyPool, model: str, key: str, response: Response) -> dict[str, Any]:
    body = {
        "provider": pool.provider,
        "key_pool": pool.name,
        "model": model,
        "request_id": response.request_id,
        "status": response.status,
        "result": response.result,
        "error": response.error,
        "media_urls": response.media_urls,
        "correlation_id": response.correlation_id,
        "key_ref": key_ref(key),
    }
    # result already is the raw response once completed; don't send it twice.
    if response.status != "completed":
        body["raw_response"] = _json_safe(response.raw_response)
    return body


def with_failover(pool: KeyPool, call) -> tuple[str, Response]:
    """Run a submission on shuffled healthy keys, moving on only for key errors."""
    keys = pool.healthy()
    random.shuffle(keys)
    last: Exception | None = None
    for key in keys:
        try:
            return key, call(pool.adapter(key))
        except (HttpProviderError, ProviderError) as error:
            if not is_key_error(error):
                raise
            pool.mark_bad(key)
            last = error
    raise GatewayError(503, f"all {len(keys)} {pool.label} keys failed with account-level errors: {last}")


def on_owning_key(pool: KeyPool, ref: str | None, call) -> tuple[str, Response]:
    """Run a follow-up (status/cancel) on the key that owns the request."""
    if not pool.keys:
        raise GatewayError(503, f"no {pool.label} keys configured")
    last: Exception | None = None
    for key in pool.ordered_for(ref):
        try:
            return key, call(pool.adapter(key))
        except HttpProviderError as error:
            if error.status_code not in _WRONG_KEY_STATUSES:
                raise
            last = error
    assert last is not None
    raise last


class SubmitBody(BaseModel):
    provider: str
    model: str
    input: dict[str, Any] = Field(default_factory=dict)
    webhook: str | None = None
    headers: dict[str, str] | None = None
    timeout: float | None = Field(default=None, gt=0, le=3600)
    key_pool: str | None = None


class FollowUpBody(BaseModel):
    provider: str
    model: str
    request_id: str
    key_ref: str | None = None
    key_pool: str | None = None

    def args(self) -> tuple[str, ...]:
        if self.provider.lower() in _MODEL_SCOPED_FOLLOW_UPS:
            return (self.model, self.request_id)
        return (self.request_id,)


def header_kwargs(headers: dict[str, str] | None, provider: str = "fal") -> dict[str, Any]:
    """`headers` is a fal keyword; other adapters would fold it into the payload."""
    if not headers or provider in _NO_HEADER_PROVIDERS:
        return {}
    return {"headers": headers}


def async_input(pool: KeyPool, body_input: dict[str, Any]) -> dict[str, Any]:
    """Provider-specific additions to an async submit's `input`.

    PixVerse: the console webhook the pool's account calls back. Read per call
    (not cached) so a new id only needs an env change, like keys.
    """
    if pool.provider != "pixverse" or body_input.get("webhook_id"):
        return body_input
    var = f"PIXVERSE_WEBHOOK_ID_{pool.name.upper()}" if pool.name else "PIXVERSE_WEBHOOK_ID"
    webhook_id = (os.environ.get(var) or "").strip()
    if not webhook_id:
        raise GatewayError(503, f"no {var} configured for {pool.label} callbacks")
    return {**body_input, "webhook_id": webhook_id}


@asynccontextmanager
async def _lifespan(_: FastAPI):
    to_thread.current_default_thread_limiter().total_tokens = THREAD_LIMIT
    for provider in PROVIDERS:
        log.info(f"Gateway(provider={provider} keys={len(pool_for(provider).keys)})")
    for label, count in named_pools().items():
        log.info(f"Gateway(pool={label} keys={count})")
    yield


app = FastAPI(title="Echonos AI Client Gateway", version="0.1.0", lifespan=_lifespan)


@app.exception_handler(GatewayError)
def _gateway_error(_, error: GatewayError):
    return JSONResponse(status_code=error.status_code, content={"error": str(error), **error.extra})


@app.exception_handler(HttpProviderError)
def _provider_http_error(_, error: HttpProviderError):
    # Keep the provider's status code: callers branch on 422 (bad input) vs 5xx.
    code = error.status_code if 400 <= error.status_code < 600 else 502
    return JSONResponse(
        status_code=code,
        content={"error": str(error), "provider_status": error.status_code, "provider_response": _json_safe(error.raw_response)},
    )


@app.exception_handler(CapabilityError)
def _capability_error(_, error: CapabilityError):
    return JSONResponse(status_code=400, content={"error": str(error)})


@app.exception_handler(TimeoutError)
def _timeout_error(_, error: TimeoutError):
    return JSONResponse(status_code=504, content={"error": str(error)})


@app.exception_handler(ProviderError)
def _provider_error(_, error: ProviderError):
    return JSONResponse(status_code=502, content={"error": str(error)})


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "providers": {name: len(pool_for(name).keys) for name in PROVIDERS},
        "key_pools": named_pools(),
    }


@app.post("/v1/submit")
def submit(body: SubmitBody) -> dict[str, Any]:
    pool = pool_for(body.provider, body.key_pool)

    def call(adapter):
        if body.timeout is not None:
            # Per-call poll deadline needs its own config; the adapter shares
            # the provider's HTTP pool, so this only costs a refcount.
            with PROVIDERS[pool.provider](
                api_key=adapter.api_keys[0], config=replace(CONFIG, poll_timeout=body.timeout)
            ) as scoped:
                return scoped.submit(
                    body.model, workflow=RAW_WORKFLOW, **header_kwargs(body.headers, pool.provider), **body.input
                )
        return adapter.submit(
            body.model, workflow=RAW_WORKFLOW, **header_kwargs(body.headers, pool.provider), **body.input
        )

    key, response = with_failover(pool, call)
    log.info(f"Submit(pool={pool.label} model={body.model} request_id={response.request_id} status={response.status})")
    return serialize(pool, body.model, key, response)


@app.post("/v1/submit_async")
def submit_async(body: SubmitBody) -> dict[str, Any]:
    if not body.webhook:
        raise GatewayError(400, "webhook is required for submit_async")
    pool = pool_for(body.provider, body.key_pool)
    body_input = async_input(pool, body.input)
    key, response = with_failover(
        pool,
        lambda adapter: adapter.submit_async(
            body.model, body.webhook, workflow=RAW_WORKFLOW, **header_kwargs(body.headers, pool.provider),
            **body_input,
        ),
    )
    log.info(f"SubmitAsync(pool={pool.label} model={body.model} request_id={response.request_id})")
    return serialize(pool, body.model, key, response)


@app.post("/v1/status")
def status(body: FollowUpBody) -> dict[str, Any]:
    pool = pool_for(body.provider, body.key_pool)
    try:
        key, response = on_owning_key(pool, body.key_ref, lambda a: a.status(*body.args()))
    except HttpProviderError as error:
        # fal reports a failed job as COMPLETED on /status and returns the
        # error from the result fetch. Surface it as a failed job, not a
        # gateway error, so callers can branch on `status`.
        if error.status_code in _WRONG_KEY_STATUSES:
            raise
        return {
            "provider": pool.provider,
            "key_pool": pool.name,
            "model": body.model,
            "request_id": body.request_id,
            "status": "failed",
            "result": None,
            "error": str(error),
            "provider_status": error.status_code,
            "raw_response": _json_safe(error.raw_response),
            "media_urls": [],
            "key_ref": body.key_ref,
        }
    return serialize(pool, body.model, key, response)


@app.post("/v1/cancel")
def cancel(body: FollowUpBody) -> dict[str, Any]:
    pool = pool_for(body.provider, body.key_pool)
    key, response = on_owning_key(pool, body.key_ref, lambda a: a.cancel(*body.args()))
    return serialize(pool, body.model, key, response)


@app.post("/v1/upload")
async def upload(provider: str, request: Request, key_pool: str | None = None) -> dict[str, Any]:
    """Re-host bytes on the provider CDN. Body is the raw file; Cloud Run caps it at 32 MB.

    Provider (and optional key pool) come from the `?provider=` / `?key_pool=`
    query parameters, since the body is raw bytes.
    Optional headers: `X-File-Name`, `X-Fal-Object-Lifecycle-Preference`.
    """
    pool = pool_for(provider, key_pool)
    if not hasattr(PROVIDERS[pool.provider], "upload"):
        raise GatewayError(400, f"{pool.provider} does not support upload")
    data = await request.body()
    if not data:
        raise GatewayError(400, "empty upload body")
    content_type = request.headers.get("content-type", "application/octet-stream")
    file_name = request.headers.get("x-file-name")
    lifecycle = request.headers.get("x-fal-object-lifecycle-preference")
    extra = {"X-Fal-Object-Lifecycle-Preference": lifecycle} if lifecycle else None

    def call():
        return with_failover(
            pool, lambda adapter: adapter.upload(data, content_type, file_name, headers=extra)
        )

    key, url = await to_thread.run_sync(call)
    log.info(f"Upload(pool={pool.label} bytes={len(data)} type={content_type})")
    return {"provider": pool.provider, "key_pool": pool.name, "url": url, "key_ref": key_ref(key)}
