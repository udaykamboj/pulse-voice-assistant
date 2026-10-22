"""Main-thread benchmark wall deadline, including framework/stream processing."""
from contextlib import contextmanager
import signal


class TurnDeadline(BaseException):
    """BaseException deliberately escapes vendor's broad Exception retry loops."""


@contextmanager
def deadline(seconds=35):
    def expired(signum, frame):
        raise TurnDeadline()
    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
