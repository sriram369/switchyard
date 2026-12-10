from switchyard.config import GatewayConfig
from switchyard.providers.base import (
    ChatResult,
    Disposition,
    Provider,
    ProviderError,
    Usage,
    classify_status,
)
from switchyard.providers.mock import MockProvider
from switchyard.providers.openai_compat import OpenAICompatProvider

__all__ = [
    "ChatResult",
    "Disposition",
    "MockProvider",
    "OpenAICompatProvider",
    "Provider",
    "ProviderError",
    "Usage",
    "build_providers",
    "classify_status",
]


def build_providers(config: GatewayConfig) -> dict[str, Provider]:
    providers: dict[str, Provider] = {}
    for name, spec in config.providers.items():
        if spec.kind == "mock":
            providers[name] = MockProvider(
                name,
                latency_ms=spec.latency_ms,
                failure_rate=spec.failure_rate,
                failure_status=spec.failure_status,
            )
        else:
            assert spec.base_url is not None  # Enforced by ProviderConfig validation.
            providers[name] = OpenAICompatProvider.from_env(
                name, base_url=spec.base_url, api_key_env=spec.api_key_env
            )
    return providers
