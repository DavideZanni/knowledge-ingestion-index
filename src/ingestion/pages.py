"""Più pagine dello stesso documento insieme.

Quasi tutto il tempo di una pagina è attesa del modello: le pagine si chiedono insieme e si
rimettono in ordine. PDFium non sopporta due usi insieme: il disegno delle pagine passa da
`one_at_a_time`.
"""

import threading
from collections import OrderedDict
from collections.abc import Callable, Collection, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context


def map_pages[A, B](work: Callable[[A], B], pages: Iterable[A], at_once: int) -> list[B]:
    """`work` su ogni pagina, `at_once` alla volta; risultati nell'ordine delle pagine. Un errore
    imprevisto ferma le pagine non ancora partite e risale."""
    pages = list(pages)
    if at_once <= 1 or len(pages) <= 1:
        return [work(page) for page in pages]
    with ThreadPoolExecutor(min(at_once, len(pages)), thread_name_prefix="page") as pool:
        # Ogni pagina ha la sua copia del contesto: nei log resta il documento giusto.
        waiting = [pool.submit(copy_context().run, work, page) for page in pages]
        try:
            return [future.result() for future in waiting]
        finally:
            for future in waiting:
                future.cancel()


def together[R](work: Callable[[], R]) -> Callable[[], R]:
    """Comincia subito `work` accanto a chi chiama; la funzione che torna aspetta il risultato."""
    pool = ThreadPoolExecutor(1, thread_name_prefix="second")
    future = pool.submit(copy_context().run, work)
    pool.shutdown(wait=False)
    return future.result


def remembered[**P, R](function: Callable[P, R], keep: int,
                        what: Collection[str]) -> Callable[P, R]:
    """La stessa funzione, che per le richieste di `what` (il primo argomento) ricorda le ultime
    `keep` risposte: la pagina disegnata serve a più letture vicine tra loro."""
    known: OrderedDict[tuple[object, ...], R] = OrderedDict()
    lock = threading.Lock()

    def looked_up(*args: P.args, **kwargs: P.kwargs) -> R:
        if kwargs or not args or args[0] not in what:
            return function(*args, **kwargs)
        with lock:  # due letture insieme della stessa pagina: si disegna una volta sola
            if args not in known:
                known[args] = function(*args, **kwargs)
            known.move_to_end(args)
            while len(known) > keep:
                known.popitem(last=False)
            return known[args]

    return looked_up


def one_at_a_time[**P, R](function: Callable[P, R]) -> Callable[P, R]:
    """La stessa funzione, mai usata da due pagine insieme."""
    lock = threading.Lock()

    def guarded(*args: P.args, **kwargs: P.kwargs) -> R:
        with lock:
            return function(*args, **kwargs)

    return guarded
