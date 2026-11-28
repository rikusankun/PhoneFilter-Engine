"""
ClickHouse client with connection pooling, retry logic, and circuit breaker.
"""
import asyncio
import logging
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncGenerator, Optional

import clickhouse_connect
from clickhouse_connect.driver import Client
from clickhouse_connect.driver.exceptions import DatabaseError, OperationalError
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
    before_sleep_log,
    stop_after_delay,
)

logger = logging.getLogger(__name__)


@dataclass
class CircuitBreakerState:
    """Circuit breaker state."""
    failures: int = 0
    last_failure_time: float = 0
    is_open: bool = False


class CircuitBreaker:
    """Circuit breaker for ClickHouse connections."""

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
        half_open_max_calls: int = 3,
    ):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.half_open_max_calls = half_open_max_calls
        self._state = CircuitBreakerState()
        self._lock = threading.Lock()
        self._half_open_calls = 0

    def call(self, func, *args, **kwargs):
        """Execute function with circuit breaker protection."""
        with self._lock:
            if self._state.is_open:
                if time.time() - self._state.last_failure_time > self.recovery_timeout:
                    # Transition to half-open
                    self._state.is_open = False
                    self._half_open_calls = 0
                    logger.info("Circuit breaker entering half-open state")
                else:
                    raise OperationalError("Circuit breaker is open")

            if not self._state.is_open and self._half_open_calls >= self.half_open_max_calls:
                raise OperationalError("Circuit breaker half-open limit reached")

            if not self._state.is_open:
                self._half_open_calls += 1

        try:
            result = func(*args, **kwargs)
            self._on_success()
            return result
        except Exception as e:
            self._on_failure()
            raise

    def _on_success(self):
        with self._lock:
            self._state.failures = 0
            self._state.is_open = False
            self._half_open_calls = 0

    def _on_failure(self):
        with self._lock:
            self._state.failures += 1
            self._state.last_failure_time = time.time()
            if self._state.failures >= self.failure_threshold:
                self._state.is_open = True
                logger.warning(f"Circuit breaker opened after {self._state.failures} failures")


class ClickHousePool:
    """ClickHouse connection pool with retry logic and circuit breaker."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 8123,
        user: str = "default",
        password: str = "",
        database: str = "phone_filter_engine",
        pool_size: int = 10,
        max_retries: int = 3,
        base_delay: float = 1.0,
        max_delay: float = 30.0,
        circuit_breaker_threshold: int = 5,
        circuit_breaker_timeout: float = 30.0,
    ):
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.database = database
        self.pool_size = pool_size
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.max_delay = max_delay

        self._pool: list[Client] = []
        self._lock = threading.Lock()
        self._created = 0

        self._circuit_breaker = CircuitBreaker(
            failure_threshold=circuit_breaker_threshold,
            recovery_timeout=circuit_breaker_timeout,
        )

        self._retry_decorator = retry(
            retry=retry_if_exception_type((OperationalError, DatabaseError)),
            wait=wait_exponential_jitter(initial=base_delay, max=max_delay),
            stop=stop_after_attempt(max_retries),
            before_sleep=before_sleep_log(logger, logging.WARNING),
        )

    def _create_client(self) -> Client:
        """Create a new ClickHouse client."""
        return clickhouse_connect.get_client(
            host=self.host,
            port=8123,
            user="default",
            password="clickhouse",
            database=self.database,
            connect_timeout=10,
            send_receive_timeout=300,
        )

    def get_client(self) -> Client:
        """Get a client from the pool or create a new one."""
        with self._lock:
            if self._pool:
                return self._pool.pop()
            if self._created < self.pool_size:
                self._created += 1
                return self._create_client()
            # Pool exhausted, create a temporary client
            return self._create_client()

    def return_client(self, client: Client) -> None:
        """Return a client to the pool."""
        with self._lock:
            if len(self._pool) < self.pool_size:
                self._pool.append(client)
            else:
                client.close()

    @asynccontextmanager
    async def connection(self) -> AsyncGenerator[Client, None]:
        """Async context manager for getting a connection."""
        client = self.get_client()
        try:
            yield client
        finally:
            self.return_client(client)

    def execute_with_retry(self, query: str, *args, **kwargs) -> Any:
        """Execute a query with retry logic and circuit breaker."""
        return self._circuit_breaker.call(self._execute_with_retry, query, *args, **kwargs)

    @retry(
        retry=retry_if_exception_type((OperationalError, DatabaseError)),
        wait=wait_exponential_jitter(initial=1, max=30),
        stop=stop_after_attempt(3),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )
    def _execute_with_retry(self, query: str, *args, **kwargs) -> Any:
        """Execute query with retry logic."""
        client = self.get_client()
        try:
            return client.query(query)
        finally:
            self.return_client(client)

    def command_with_retry(self, query: str, *args, **kwargs) -> Any:
        """Execute a command with retry logic and circuit breaker."""
        return self._circuit_breaker.call(self._command_with_retry, query)

    @retry(
        retry=retry_if_exception_type((OperationalError, DatabaseError)),
        wait=wait_exponential_jitter(initial=1, max=30),
        stop=stop_after_attempt(3),
        before_sleep=before_sleep_log(logger, logging.WARNING),
    )
    def _command_with_retry(self, query: str) -> Any:
        """Execute command with retry logic."""
        client = self.get_client()
        try:
            client.command(query)
        finally:
            self.return_client(client)

    def close_all(self) -> None:
        """Close all connections in the pool."""
        with self._lock:
            for client in self._pool:
                client.close()
            self._pool.clear()
            self._created = 0

    def health_check(self) -> bool:
        """Check if the pool is healthy."""
        try:
            client = self.get_client()
            client.command("SELECT 1")
            self.return_client(client)
            return True
        except Exception as e:
            logger.error(f"Health check failed: {e}")
            return False


# Global pool instance
_pool: Optional[ClickHousePool] = None
_pool_lock = threading.Lock()


def get_pool() -> ClickHousePool:
    """Get the global connection pool."""
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ClickHousePool()
        return _pool


def close_pool() -> None:
    """Close the global connection pool."""
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close_all()
            _pool = None