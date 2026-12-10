from sentry_sdk import capture_exception as _capture_exception  # noqa


def capture_exception(error: BaseException | None = None) -> str | None:
    return _capture_exception(error)
