"""Provider-neutral error hierarchy. `retryable` drives the router's retry/fallback policy."""


class GatewayError(Exception):
    retryable = False
    http_status = 502
    code = "gateway_error"

    def __init__(self, message: str, *, provider: str | None = None):
        super().__init__(message)
        self.provider = provider


class ProviderAuthError(GatewayError):
    code = "provider_auth"  # invalid/expired credentials: retrying will not help


class ProviderBadRequest(GatewayError):
    code = "provider_bad_request"
    http_status = 400


class ProviderNotFound(GatewayError):
    code = "provider_model_not_found"


class ProviderRefused(GatewayError):
    code = "provider_refused"
    http_status = 422


class ProviderRateLimited(GatewayError):
    retryable = True
    code = "provider_rate_limited"
    http_status = 429


class ProviderTimeout(GatewayError):
    retryable = True
    code = "provider_timeout"
    http_status = 504


class ProviderUnavailable(GatewayError):
    retryable = True  # 5xx, overloaded, connection errors
    code = "provider_unavailable"
    http_status = 503


class NoModelAvailable(GatewayError):
    code = "no_model_available"
    http_status = 503
