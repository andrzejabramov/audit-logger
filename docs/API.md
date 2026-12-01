```markdown
# audit-logger API Documentation

## Base URL
```

http://localhost:8002

````

## Endpoints

### POST /events

Принимает событие аудита.

**Request:**
```json
{
  "timestamp": "2026-12-02T10:30:00Z",
  "event_type": "docker_operation",
  "correlation_id": "550e8400-e29b-41d4-a716-446655440000",
  "client_id": "agent",
  "status": "success",
  "operation": "build",
  "container": "frontend",
  "duration_ms": 1234.5
}
````

**Response:**

```json
{
  "status": "accepted",
  "event_type": "docker_operation"
}
```

### GET /events

Возвращает события с фильтрацией и пагинацией.

**Query Parameters:**

- `since` (datetime, optional) — ISO timestamp
- `event_type` (string, optional) — фильтр по типу
- `operation` (string, optional) — фильтр по операции
- `container` (string, optional) — фильтр по контейнеру
- `status` (string, optional) — фильтр по статусу
- `limit` (int, default: 100) — количество событий
- `offset` (int, default: 0) — смещение

**Response:**

```json
{
  "events": [...],
  "total": 150,
  "limit": 100,
  "offset": 0
}
```

### GET /events/stats

Возвращает статистику.

**Response:**

```json
{
  "total_events": 1500,
  "total_size_bytes": 5242880,
  "current_log_file": "./logs/audit.jsonl",
  "current_log_size_bytes": 1048576,
  "rotated_files": 3
}
```

### GET /health

Health-check.

**Response:**

```json
{
  "status": "ok",
  "service": "audit-logger",
  "version": "0.1.0",
  "events_count": 1500,
  "log_file": "./logs/audit.jsonl",
  "log_file_size_bytes": 1048576
}
```

````

---

## Файл 9: `tests/test_file_backend.py`

```python
"""
Тесты для app/storage/file_backend.py.
"""

import pytest
from datetime import datetime
from pathlib import Path
import tempfile
import shutil

from app.models import AuditEvent, EventType, EventStatus
from app.storage.file_backend import FileBackend, StorageSettings


@pytest.fixture
def temp_dir():
    """Создаёт временную директорию для тестов."""
    tmp = tempfile.mkdtemp()
    yield tmp
    shutil.rmtree(tmp)


@pytest.fixture
def backend(temp_dir):
    """Создаёт FileBackend с временной директорией."""
    settings = StorageSettings(
        log_file_path=f"{temp_dir}/test.jsonl",
        max_bytes=1024,  # 1 KB для тестов
        backup_count=3,
    )
    return FileBackend(settings)


@pytest.mark.asyncio
async def test_save_and_read_event(backend):
    """Сохранение и чтение события."""
    event = AuditEvent(
        event_type=EventType.REQUEST,
        status=EventStatus.SUCCESS,
        operation="test",
    )

    await backend.save_event(event)
    events, total = await backend.get_events()

    assert total == 1
    assert events[0].event_type == EventType.REQUEST
    assert events[0].operation == "test"


@pytest.mark.asyncio
async def test_filter_by_event_type(backend):
    """Фильтрация по типу события."""
    await backend.save_event(AuditEvent(event_type=EventType.REQUEST, status=EventStatus.SUCCESS))
    await backend.save_event(AuditEvent(event_type=EventType.DOCKER_OPERATION, status=EventStatus.SUCCESS))
    await backend.save_event(AuditEvent(event_type=EventType.REQUEST, status=EventStatus.SUCCESS))

    events, total = await backend.get_events(event_type="request")

    assert total == 2
    assert all(e.event_type == EventType.REQUEST for e in events)


@pytest.mark.asyncio
async def test_pagination(backend):
    """Пагинация."""
    for i in range(10):
        await backend.save_event(AuditEvent(
            event_type=EventType.REQUEST,
            status=EventStatus.SUCCESS,
            details={"index": i},
        ))

    events, total = await backend.get_events(limit=3, offset=2)

    assert total == 10
    assert len(events) == 3


@pytest.mark.asyncio
async def test_rotation(backend):
    """Ротация файлов при превышении размера."""
    # Записываем много событий, чтобы превысить лимит 1 KB
    for i in range(100):
        await backend.save_event(AuditEvent(
            event_type=EventType.REQUEST,
            status=EventStatus.SUCCESS,
            details={"data": "x" * 50},  # Увеличиваем размер
        ))

    stats = await backend.get_stats()

    # Должны появиться ротированные файлы
    assert stats["rotated_files"] > 0
    assert stats["total_events"] == 100


@pytest.mark.asyncio
async def test_get_stats(backend):
    """Получение статистики."""
    await backend.save_event(AuditEvent(event_type=EventType.REQUEST, status=EventStatus.SUCCESS))

    stats = await backend.get_stats()

    assert stats["total_events"] == 1
    assert stats["current_log_size_bytes"] > 0
````

---
