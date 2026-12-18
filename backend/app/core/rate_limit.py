"""
Limitação de tentativas em memória (janela deslizante).

LIMITAÇÕES: o estado fica na memória de UM processo. Com vários workers
(uvicorn --workers N, várias instâncias, containers) cada processo conta
separadamente, e um reinício zera tudo. Isto NÃO é proteção distribuída:
para isso seria preciso um armazenamento compartilhado (ex.: Redis) ou
limitação no proxy reverso.
"""

import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, Hashable, Tuple


class SlidingWindowLimiter:
    """Memória limitada a chaves com tentativas dentro da janela: chaves vazias
    são removidas na hora e as expiradas numa varredura periódica. Ainda assim,
    dentro de uma janela o número de chaves cresce com o volume de requisições
    de e-mails/IPs distintos (até a próxima varredura)."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        sweep_interval: float = 60.0,
    ):
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: Dict[Hashable, Deque[float]] = {}
        self._windows: Dict[Hashable, float] = {}
        self._sweep_interval = sweep_interval
        self._last_sweep = clock()

    def _prune(self, key: Hashable, window: float, now: float) -> int:
        """Descarta tentativas fora da janela; remove a chave se esvaziar.
        Devolve quantas tentativas restam. Chamar com o lock adquirido."""
        hits = self._hits.get(key)
        if hits is None:
            return 0
        while hits and hits[0] <= now - window:
            hits.popleft()
        if not hits:
            del self._hits[key]
            self._windows.pop(key, None)
            return 0
        return len(hits)

    def _add(self, key: Hashable, window: float, now: float) -> None:
        self._hits.setdefault(key, deque()).append(now)
        self._windows[key] = window

    def _maybe_sweep(self, now: float) -> None:
        if now - self._last_sweep < self._sweep_interval:
            return
        self._last_sweep = now
        for key in list(self._hits):
            self._prune(key, self._windows.get(key, 0.0), now)

    def hit(self, key: Hashable, limit: int, window_seconds: float) -> bool:
        """Registra uma tentativa. Devolve False se o limite já foi atingido
        (a tentativa recusada não é contada)."""
        now = self._clock()
        with self._lock:
            self._maybe_sweep(now)
            if self._prune(key, window_seconds, now) >= limit:
                return False
            self._add(key, window_seconds, now)
            return True

    def check_all(self, rules: Tuple[Tuple[Hashable, int, float], ...]) -> bool:
        """Verifica várias regras de uma vez: só registra a tentativa se
        TODAS permitirem (evita consumir cota de uma regra quando outra recusa)."""
        now = self._clock()
        with self._lock:
            self._maybe_sweep(now)
            for key, limit, window in rules:
                if self._prune(key, window, now) >= limit:
                    return False
            for key, _limit, window in rules:
                self._add(key, window, now)
            return True

    def key_count(self) -> int:
        with self._lock:
            return len(self._hits)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._windows.clear()
            self._last_sweep = self._clock()


# Instâncias usadas pela API (ver app/api/auth.py e app/api/users.py)
login_limiter = SlidingWindowLimiter()
register_limiter = SlidingWindowLimiter()

LOGIN_PER_IP_EMAIL = 5      # por minuto, por combinação IP + e-mail
LOGIN_PER_IP = 20           # por minuto, por IP
REGISTER_PER_IP = 3         # por hora, por IP
