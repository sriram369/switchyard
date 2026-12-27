"""Gateway configuration, loaded from YAML and validated up front.

Everything that changes routing or cost behavior lives here so a reviewer can read one file and
know what the gateway will do. Validation fails at startup, never mid-request.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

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
    # Turn on Claude's prompt cache in requests that have tools or earlier answers (ADR 0012).
    # Unset means: if this is OpenRouter.
    claude_cache_marks: bool | None = None
    # Mock-only knobs, used by tests and the no-key mock mode.
    latency_ms: float = Field(default=0.0, ge=0)
    failure_rate: float = Field(default=0.0, ge=0, le=1)
    failure_status: int = 503

    @model_validator(mode="after")
    def _openai_needs_url(self) -> Self:
        if self.kind == "openai" and not self.base_url:
            raise ValueError("openai providers need base_url")
        return self

    @property
    def marks_claude(self) -> bool:
        if self.claude_cache_marks is not None:
            return self.claude_cache_marks
        host = urlsplit(self.base_url or "").hostname or ""
        return host == "openrouter.ai" or host.endswith(".openrouter.ai")


class Prices(_Strict):
    """USD per million tokens. A cache price that is missing counts as the input price."""

    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)
    # Input that the provider still knew from an earlier request, and input that it now remembers.
    cache_read_per_mtok: float | None = Field(default=None, ge=0)
    cache_write_per_mtok: float | None = Field(default=None, ge=0)
    # For the longer lifetime that an app can ask for (1 hour with Claude, 12 hours with GPT).
    cache_write_long_per_mtok: float | None = Field(default=None, ge=0)


class LongPromptPrices(Prices):
    """Some models charge more for the whole request if its prompt is long."""

    from_tokens: int = Field(gt=0)


class Target(Prices):
    """One concrete model on one provider, with its prices."""

    provider: str
    model: str
    long_prompt: LongPromptPrices | None = None

    @property
    def key(self) -> str:
        return f"{self.provider}/{self.model}"

    def prices(self, prompt_tokens: int) -> Prices:
        long = self.long_prompt
        return long if long is not None and prompt_tokens >= long.from_tokens else self


class Route(_Strict):
    """A public model name. Targets are tried in order: the first is preferred, the rest are
    fallbacks."""

    targets: tuple[Target, ...] = Field(min_length=1)
    # Replaces the providers' `timeout_s` on this route, for models that take longer to think.
    timeout_s: float | None = Field(default=None, gt=0)


class AutoRouting(_Strict):
    """Requests for model "auto" go to `simple` or `complex` based on a difficulty score. Not
    recommended: always using the cheap route was about as good for a third of the cost (ADR 0013).
    """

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
    # Until the answer, or with streaming until its first piece, over all attempts.
    request_deadline_s: float = Field(default=60.0, gt=0)
    # The longest that one streamed answer may take from its first piece to its end.
    stream_max_s: float = Field(default=600.0, gt=0)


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


class ClaimCheckConfig(_Strict):
    """Settings for the claim check (ADR 0008). It runs only when a request asks for it with
    `x-switchyard-verify: observe` or `enforce`."""

    extractor: Literal["rules", "model"] = "rules"
    # Route of the small model that lists claims. Used only by the "model" extractor.
    model_route: str | None = None
    # Extra answers `enforce` may ask for when a claim goes against the record.
    max_retries: int = Field(default=1, ge=0, le=2)
    # Where the final "Not confirmed" notice goes: into the answer, or only into the headers.
    notice: Literal["text", "header"] = "text"
    # Tools the agent calls to hand in its final answer, such as submit_report.
    report_tools: tuple[str, ...] = ()
    # Write tool -> the tools that can read its result. An empty list means nothing can.
    read_back: dict[str, tuple[str, ...]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.extractor == "model" and self.model_route is None:
            raise ValueError("claim_check.extractor: model needs claim_check.model_route")
        both = set(self.read_back) & {t for readers in self.read_back.values() for t in readers}
        if both:
            raise ValueError(f"claim_check.read_back uses {sorted(both)} as write and read tools")
        return self


class GatewayConfig(_Strict):
    auth: AuthConfig = AuthConfig()
    state: StateConfig = StateConfig()
    providers: dict[str, ProviderConfig]
    routes: dict[str, Route] = Field(min_length=1)
    auto: AutoRouting | None = None
    cache: CacheConfig = CacheConfig()
    resilience: ResilienceConfig = ResilienceConfig()
    claim_check: ClaimCheckConfig = ClaimCheckConfig()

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
        for name, route in self.routes.items():
            if route.timeout_s is not None and route.timeout_s >= deadline / 2:
                raise ValueError(
                    f"route {name!r} timeout_s {route.timeout_s:g} must be under half of "
                    f"resilience.request_deadline_s ({deadline:g}) so a timeout can fail over"
                )
        if self.auto is not None:
            for tier in (self.auto.simple, self.auto.complex):
                if tier not in self.routes:
                    raise ValueError(f"auto routing points at unknown route {tier!r}")
        claim_route = self.claim_check.model_route
        if claim_route is not None and claim_route not in self.routes:
            raise ValueError(f"claim_check.model_route is an unknown route {claim_route!r}")
        return self

    def timeout_for(self, route: str, target: Target) -> float:
        """The longest wait for an answer, or for a streamed answer's next piece."""
        return self.routes[route].timeout_s or self.providers[target.provider].timeout_s


def load_config(path: str | Path) -> GatewayConfig:
    return parse_config(Path(path).read_text())


def parse_config(text: str) -> GatewayConfig:
    return GatewayConfig.model_validate(yaml.safe_load(text))
