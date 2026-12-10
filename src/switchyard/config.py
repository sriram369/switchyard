"""Gateway configuration, loaded from YAML and validated up front.

Everything that changes routing or cost behavior lives here so a reviewer can read one file and
know what the gateway will do. Validation fails at startup, never mid-request.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProviderConfig(_Strict):
    """An upstream that serves chat completions."""

    kind: Literal["openai", "mock"]
    base_url: str | None = None
    api_key_env: str | None = None
    timeout_s: float = Field(default=20.0, gt=0)
    # Mock-only knobs, used by tests and local demos.
    latency_ms: float = Field(default=0.0, ge=0)
    failure_rate: float = Field(default=0.0, ge=0, le=1)
    failure_status: int = 503

    @model_validator(mode="after")
    def _openai_needs_url(self) -> Self:
        if self.kind == "openai" and not self.base_url:
            raise ValueError("openai providers need base_url")
        return self


class Target(_Strict):
    """One concrete model on one provider, with its price in USD per million tokens."""

    provider: str
    model: str
    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)

    @property
    def key(self) -> str:
        return f"{self.provider}/{self.model}"


class Route(_Strict):
    """A public model name. Targets are tried in order: the first is preferred, the rest are
    fallbacks."""

    targets: tuple[Target, ...] = Field(min_length=1)


class AutoRouting(_Strict):
    """Requests for model "auto" go to `simple` or `complex` based on a difficulty score."""

    simple: str
    complex: str
    threshold: float = Field(default=0.5, ge=0, le=1)


class CacheConfig(_Strict):
    enabled: bool = True
    ttl_s: float = Field(default=3600.0, gt=0)
    max_entries: int = Field(default=10_000, gt=0)


class ResilienceConfig(_Strict):
    attempts_per_target: int = Field(default=2, ge=1)
    backoff_base_s: float = Field(default=0.2, ge=0)
    backoff_max_s: float = Field(default=2.0, ge=0)
    breaker_failure_threshold: int = Field(default=5, ge=1)
    breaker_reset_s: float = Field(default=30.0, gt=0)
    request_deadline_s: float = Field(default=60.0, gt=0)


class ClientLimit(_Strict):
    per_minute: int | None = Field(default=None, gt=0)
    daily_budget_usd: float | None = Field(default=None, gt=0)


class AuthConfig(_Strict):
    """Client keys come from an env var as "name:key,name2:key2". The name becomes the user that
    spend is attributed to, so attribution can't be spoofed with a header."""

    required: bool = True
    keys_env: str = "SWITCHYARD_API_KEYS"
    # Clients that may read everyone's usage; every other client sees only its own.
    admin_clients: tuple[str, ...] = ()
    # Optional per-client request rate and daily spend cap, enforced across instances.
    client_limits: dict[str, ClientLimit] = Field(default_factory=dict)


class StateConfig(_Strict):
    """Where shared state lives. Unset env vars mean in-process memory, which is right for one
    server and wrong for serverless; require_shared makes that mistake a startup error."""

    require_shared: bool = False
    redis_url_env: str = "REDIS_URL"
    database_url_env: str = "DATABASE_URL"
    key_prefix: str = Field(default="switchyard", pattern=r"^[a-z0-9_-]+$")


class DemoConfig(_Strict):
    """A public, keyless endpoint for the website's live demo. Every limit here exists because the
    gateway spends real money on behalf of anonymous visitors."""

    enabled: bool = False
    routes: tuple[str, ...] = ("auto", "fast")
    max_prompt_chars: int = Field(default=500, gt=0, le=4000)
    max_tokens: int = Field(default=200, gt=0, le=2000)
    per_ip_per_minute: int = Field(default=10, gt=0)
    global_per_minute: int = Field(default=120, gt=0)
    daily_budget_usd: float = Field(default=1.0, gt=0)
    allowed_origins: tuple[str, ...] = ()
    # Use the first X-Forwarded-For entry as the client IP. Only safe behind a proxy that sets it
    # and discards client-sent values (Vercel does); otherwise anyone can rotate the header to
    # dodge the per-IP limit, so the default is the TCP peer address.
    trust_forwarded_for: bool = False
    # Merged into every demo request, e.g. {"reasoning": {"effort": "low"}} so a reasoning model
    # doesn't spend the small max_tokens budget thinking and return an empty reply.
    extra_params: dict[str, Any] = Field(default_factory=dict)


class GatewayConfig(_Strict):
    auth: AuthConfig = AuthConfig()
    state: StateConfig = StateConfig()
    providers: dict[str, ProviderConfig]
    routes: dict[str, Route] = Field(min_length=1)
    auto: AutoRouting | None = None
    cache: CacheConfig = CacheConfig()
    resilience: ResilienceConfig = ResilienceConfig()
    demo: DemoConfig = DemoConfig()

    @model_validator(mode="after")
    def _references_resolve(self) -> Self:
        for name, route in self.routes.items():
            if name == "auto":
                raise ValueError('"auto" is reserved for automatic routing')
            for target in route.targets:
                if target.provider not in self.providers:
                    raise ValueError(f"route {name!r} uses unknown provider {target.provider!r}")
        deadline = self.resilience.request_deadline_s
        for name, provider in self.providers.items():
            # A timed-out attempt fails over, so the deadline must leave room for at least one
            # more target after a full timeout.
            if provider.timeout_s >= deadline / 2:
                raise ValueError(
                    f"provider {name!r} timeout_s {provider.timeout_s:g} must be under half of "
                    f"resilience.request_deadline_s ({deadline:g}) so a timeout can fail over"
                )
        for name in self.demo.routes if self.demo.enabled else ():
            if name == "auto" and self.auto is None:
                raise ValueError('demo allows "auto" but auto routing is not configured')
            if name != "auto" and name not in self.routes:
                raise ValueError(f"demo allows unknown route {name!r}")
        if self.auto is not None:
            for tier in (self.auto.simple, self.auto.complex):
                if tier not in self.routes:
                    raise ValueError(f"auto routing points at unknown route {tier!r}")
        return self


def load_config(path: str | Path) -> GatewayConfig:
    data = yaml.safe_load(Path(path).read_text())
    return GatewayConfig.model_validate(data)
