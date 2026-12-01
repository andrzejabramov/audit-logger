"""
Pydantic-модели для audit-logger.

Эти модели должны быть идентичны моделям в infra-proxy для консистентности.
Все события, которые infra-proxy отправляет через HTTP API, десериализуются
в эти модели.

Типы событий:
- request: HTTP-запрос к infra-proxy
- docker_operation: операция с Docker (build, restart, exec, etc.)
- policy_violation: нарушение политики безопасности
- error: необработанная ошибка
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class EventType(str, Enum):
    """Типы событий аудита."""

    REQUEST = "request"
    DOCKER_OPERATION = "docker_operation"
    POLICY_VIOLATION = "policy_violation"
    ERROR = "error"


class EventStatus(str, Enum):
    """Статус выполнения операции."""

    SUCCESS = "success"
    FAILURE = "failure"
    DENIED = "denied"


class AuditEvent(BaseModel):
    """
    Структурированное событие аудита.

    Все поля опциональны кроме timestamp и event_type — это позволяет
    логировать разные типы событий без дублирования кода.

    Поля:
    - timestamp: время события (UTC)
    - event_type: тип события
    - correlation_id: ID для связывания связанных событий
    - client_id: идентификатор клиента (агента)
    - status: статус выполнения
    - operation: название операции (build, restart, exec, etc.)
    - container: имя контейнера (если применимо)
    - endpoint: HTTP endpoint (для request событий)
    - method: HTTP метод (для request событий)
    - duration_ms: время выполнения в миллисекундах
    - error_code: код ошибки (если есть)
    - error_message: сообщение об ошибке (если есть)
    - details: дополнительные данные (без чувствительной информации!)
    """

    timestamp: datetime = Field(default_factory=lambda: datetime.now())
    event_type: EventType
    correlation_id: str = Field(default_factory=lambda: "unknown")
    client_id: str = "agent"
    status: EventStatus = EventStatus.SUCCESS

    # Контекст операции
    operation: str | None = None
    container: str | None = None
    endpoint: str | None = None
    method: str | None = None

    # Результаты
    duration_ms: float | None = None
    error_code: str | None = None
    error_message: str | None = None

    # Дополнительные данные
    details: dict[str, Any] = Field(default_factory=dict)

    model_config = {
        "json_schema_extra": {
            "example": {
                "timestamp": "2026-12-02T10:30:00Z",
                "event_type": "docker_operation",
                "correlation_id": "550e8400-e29b-41d4-a716-446655440000",
                "client_id": "agent",
                "status": "success",
                "operation": "build",
                "container": "frontend",
                "duration_ms": 1234.5,
            }
        }
    }


class AuditEventResponse(BaseModel):
    """Ответ API для списка событий."""

    events: list[AuditEvent]
    total: int
    limit: int
    offset: int


class HealthResponse(BaseModel):
    """Ответ health-check endpoint."""

    status: str
    service: str
    version: str
    events_count: int
    log_file: str
    log_file_size_bytes: int
