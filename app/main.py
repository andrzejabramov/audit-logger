"""
Главный модуль audit-logger.

FastAPI-приложение для приёма и хранения событий аудита.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from .models import AuditEvent, AuditEventResponse, HealthResponse
from .storage.file_backend import FileBackend, StorageSettings

# Настраиваем логирование
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Singleton для backend
_backend: FileBackend | None = None


def get_backend() -> FileBackend:
    """Возвращает singleton FileBackend."""
    global _backend
    if _backend is None:
        _backend = FileBackend.from_settings()
    return _backend


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan контекст: startup и shutdown."""
    logger.info("Запуск audit-logger...")
    backend = get_backend()
    stats = await backend.get_stats()
    logger.info("Хранилище инициализировано: %s", stats)
    yield
    logger.info("Остановка audit-logger...")


app = FastAPI(
    title="audit-logger",
    description="Сервис централизованного логирования событий",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.post("/events", status_code=201)
async def receive_event(event: AuditEvent) -> dict[str, str]:
    """
    Принимает событие аудита от infra-proxy или других сервисов.

    Событие сохраняется в JSONL-файл с ротацией.
    """
    backend = get_backend()
    await backend.save_event(event)
    return {"status": "accepted", "event_type": event.event_type.value}


@app.get("/events", response_model=AuditEventResponse)
async def get_events(
    since: datetime | None = Query(
        None, description="С какого времени (ISO timestamp)"
    ),
    event_type: str | None = Query(None, description="Фильтр по типу события"),
    operation: str | None = Query(None, description="Фильтр по операции"),
    container: str | None = Query(None, description="Фильтр по контейнеру"),
    status: str | None = Query(None, description="Фильтр по статусу"),
    limit: int = Query(100, ge=1, le=1000, description="Количество событий"),
    offset: int = Query(0, ge=0, description="Смещение для пагинации"),
) -> AuditEventResponse:
    """
    Возвращает события аудита с фильтрацией и пагинацией.

    Полезно для анализа: "что делал агент за последний час?"
    """
    backend = get_backend()

    events, total = await backend.get_events(
        limit=limit,
        offset=offset,
        event_type=event_type,
        operation=operation,
        container=container,
        status=status,
        since=since,
    )

    return AuditEventResponse(
        events=events,
        total=total,
        limit=limit,
        offset=offset,
    )


@app.get("/events/stats")
async def get_stats() -> dict:
    """
    Возвращает статистику по событиям.

    Полезно для мониторинга: сколько событий, размер файлов.
    """
    backend = get_backend()
    return await backend.get_stats()


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Health-check endpoint."""
    backend = get_backend()
    stats = await backend.get_stats()

    return HealthResponse(
        status="ok",
        service="audit-logger",
        version="0.1.0",
        events_count=stats["total_events"],
        log_file=stats["current_log_file"],
        log_file_size_bytes=stats["current_log_size_bytes"],
    )


@app.get("/")
async def root() -> dict:
    """Корневой endpoint."""
    return {
        "service": "audit-logger",
        "description": "Сервис централизованного логирования событий",
        "docs": "/docs",
        "health": "/health",
    }
