import pytest

# show what differs in the asserts of the shared helpers
pytest.register_assert_rewrite("tests.hancom")


def pytest_sessionfinish(session):
    """Quit the Hancom this process started (atexit does not run in xdist workers)."""
    from .hancom import hancom

    if hancom.cache_info().currsize:
        hancom().quit()
