"""Lo stop pulito del giro: un segnale lo ferma, il lucchetto si libera e il rapporto si scrive."""

import signal
import threading
from collections.abc import Callable
from typing import Any


def install_stop_signals() -> Callable[[], None]:
    """SIGTERM and SIGINT raise KeyboardInterrupt once (Interrupt); later
    signals are ignored so the lock release is not cut. Returns the function that restores the
    previous handlers. Outside the main thread nothing is installed."""
    if threading.current_thread() is not threading.main_thread():
        return lambda: None
    fired = False

    def handler(signum: int, frame: Any) -> None:
        nonlocal fired
        if fired:
            return
        fired = True
        raise KeyboardInterrupt

    previous = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}
    for number in previous:
        signal.signal(number, handler)

    def restore() -> None:
        for number, old in previous.items():
            signal.signal(number, old)

    return restore
