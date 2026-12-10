from sentry_sdk.scrubber import DEFAULT_DENYLIST, EventScrubber


def build_event_scrubber():
    """Keep API tokens out of Sentry events.

    DRF's TokenAuthentication holds the raw token in a local variable named `key`,
    and WSGI environ dicts nest it under `HTTP_AUTHORIZATION`. Neither is covered
    by the default scrubber.
    """
    return EventScrubber(
        denylist=DEFAULT_DENYLIST + ["key", "http_authorization"],
        recursive=True,
        send_default_pii=True,
    )
