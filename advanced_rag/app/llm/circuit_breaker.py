"""
Circuit Breaker — disables a provider entirely when it's failing consistently.

Implements the circuit-breaker pattern:
  - CLOSED (normal):  Requests flow through. Errors are tracked.
  - OPEN (tripped):   Provider is disabled. All requests short-circuit.
  - HALF_OPEN:        After a cooldown, allow one probe request. If it
                      succeeds, reset to CLOSED. If it fails, back to OPEN.

Thresholds:
  - Opens after 5 consecutive failures OR >50% of keys on cooldown
  - Stays open for 120s before trying a half-open probe
"""

import time
from enum import Enum
from dataclasses import dataclass, field
from typing import Optional

from loguru import logger


class CircuitState(str, Enum):
    CLOSED = "closed"       # Normal — requests flow through
    OPEN = "open"           # Tripped — provider disabled
    HALF_OPEN = "half_open" # Probe — testing if provider recovered


@dataclass
class CircuitBreaker:
    """Per-provider circuit breaker."""

    name: str
    failure_threshold: int = 5        # Open after N consecutive failures
    cooldown_ratio: float = 0.5       # Open if >50% keys on cooldown
    recovery_timeout: float = 30.0    # Seconds before probe (OPEN → HALF_OPEN)
    state: CircuitState = CircuitState.CLOSED
    consecutive_failures: int = 0
    last_failure_time: float = 0.0
    last_state_change: float = field(default_factory=time.time)
    total_trips: int = 0              # How many times the breaker has tripped

    def record_success(self) -> None:
        """Record a successful call — reset failures or close half-open."""
        if self.state == CircuitState.HALF_OPEN:
            logger.info(f"✅ Circuit breaker [{self.name}] — probe succeeded, CLOSING")
            self._transition(CircuitState.CLOSED)

        self.consecutive_failures = 0

    def record_failure(self) -> None:
        """Record a failed call — increment count, maybe trip breaker."""
        self.consecutive_failures += 1
        self.last_failure_time = time.time()

        if self.state == CircuitState.HALF_OPEN:
            logger.warning(f"⚠️ Circuit breaker [{self.name}] — probe failed, re-OPENING")
            self._transition(CircuitState.OPEN)
            return

        if self.consecutive_failures >= self.failure_threshold:
            logger.warning(
                f"🔴 Circuit breaker [{self.name}] TRIPPED — "
                f"{self.consecutive_failures} consecutive failures"
            )
            self._transition(CircuitState.OPEN)

    def check_cooldown_ratio(self, available: int, total: int) -> None:
        """Trip the breaker if too many keys are on cooldown."""
        if total == 0:
            return

        ratio = 1.0 - (available / total)
        if ratio >= self.cooldown_ratio and self.state == CircuitState.CLOSED:
            logger.warning(
                f"🔴 Circuit breaker [{self.name}] TRIPPED — "
                f"{ratio:.0%} keys on cooldown ({available}/{total} available)"
            )
            self._transition(CircuitState.OPEN)

    @property
    def is_allowed(self) -> bool:
        """
        Check if a request is allowed through this breaker.
        Automatically transitions OPEN → HALF_OPEN after recovery_timeout.
        """
        if self.state == CircuitState.CLOSED:
            return True

        if self.state == CircuitState.OPEN:
            elapsed = time.time() - self.last_state_change
            if elapsed >= self.recovery_timeout:
                logger.info(
                    f"🟡 Circuit breaker [{self.name}] — "
                    f"recovery timeout reached, trying HALF_OPEN probe"
                )
                self._transition(CircuitState.HALF_OPEN)
                return True
            return False

        # HALF_OPEN — allow exactly one probe
        return True

    def _transition(self, new_state: CircuitState) -> None:
        """Change state and log the transition."""
        old_state = self.state
        self.state = new_state
        self.last_state_change = time.time()
        if new_state == CircuitState.OPEN:
            self.total_trips += 1
        if new_state == CircuitState.CLOSED:
            self.consecutive_failures = 0

        logger.debug(
            f"Circuit [{self.name}]: {old_state.value} → {new_state.value}"
        )

    def get_status(self) -> dict:
        """Get breaker status for monitoring."""
        return {
            "state": self.state.value,
            "consecutive_failures": self.consecutive_failures,
            "total_trips": self.total_trips,
            "seconds_in_state": round(time.time() - self.last_state_change, 1),
            "recovery_timeout_s": self.recovery_timeout,
        }
