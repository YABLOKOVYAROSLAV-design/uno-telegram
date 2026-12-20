"""Opt-in Sentry monitoring; never required for gameplay."""
import os
import logging

def scrub(event, hint=None):
    for key in ("request", "user", "extra", "breadcrumbs", "contexts", "logentry", "message", "transaction", "tags"):
        event.pop(key, None)
    for value in event.get("exception", {}).get("values", []):
        value["value"] = "Application exception (details redacted)"
        for frame in value.get("stacktrace", {}).get("frames", []):
            for key in ("vars", "pre_context", "post_context", "context_line", "abs_path"):
                frame.pop(key, None)
    return event

def initialize():
    dsn = os.getenv("SENTRY_DSN", "")
    if not dsn:
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.aiohttp import AioHttpIntegration
        sentry_sdk.init(
            dsn=dsn,
            environment=os.getenv("SENTRY_ENVIRONMENT", "development"),
            release=os.getenv("RAILWAY_GIT_COMMIT_SHA") or None,
            send_default_pii=False,
            include_local_variables=False,
            max_request_body_size="never",
            default_integrations=False,
            integrations=[AioHttpIntegration()],
            before_send=scrub,
            traces_sample_rate=0.0,
        )
        return True
    except Exception:
        logging.getLogger(__name__).warning("Sentry initialization failed")
        return False
