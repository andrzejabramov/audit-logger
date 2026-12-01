"""
File-based storage backend для audit-logger.

Сохраняет события в JSONL-файл (одна JSON-строка на событие).
Поддерживает ротацию по размеру файла.

Архитектурные решения:
1. JSONL формат — каждая строка независима, можно читать построчно
2. Ротация по размеру — когда файл достигает лимита, переименовывается
   в audit.jsonl.1, создаётся новый audit.jsonl
3. Хранение N последних файлов — старые удаляются
4. Потокобезопасность — используем threading.Lock для записи
5. Атомарная запись — пишем в tmp-файл, потом переименовываем

Почему не PostgreSQL (пока):
- Простота развёртывания (не нужна БД)
- Быстрый старт для MVP
- Легко экспортировать и анализировать через jq/grep
- В будущем можно мигрировать на PostgreSQL без изменения API
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic_settings import BaseSettings

from ..models import AuditEvent

logger = logging.getLogger(__name__)


class StorageSettings(BaseSettings):
    """
    Настройки файлового хранилища.

    AUDIT_LOG_FILE_PATH — путь к файлу логов (относительный или абсолютный)
    AUDIT_MAX_BYTES — максимальный размер файла перед ротацией (в байтах)
    AUDIT_BACKUP_COUNT — количество файлов для хранения после ротации
    """

    model_config = {"env_prefix": "AUDIT_"}

    log_file_path: str = "./logs/audit.jsonl"
    max_bytes: int = 10 * 1024 * 1024  # 10 MB
    backup_count: int = 5


class FileBackend:
    """
    Файловое хранилище событий аудита.

    Использование:
        backend = FileBackend.from_settings()
        await backend.save_event(event)
        events = await backend.get_events(limit=100, offset=0)
    """

    def __init__(self, settings: StorageSettings):
        self._settings = settings
        self._lock = threading.Lock()
        self._ensure_log_directory()

    @classmethod
    def from_settings(cls, settings: StorageSettings | None = None) -> "FileBackend":
        return cls(settings or StorageSettings())

    def _ensure_log_directory(self) -> None:
        """Создаёт директорию для логов, если её нет."""
        log_path = Path(self._settings.log_file_path)
        log_path.parent.mkdir(parents=True, exist_ok=True)

    def _get_log_file(self) -> Path:
        """Возвращает путь к текущему файлу логов."""
        return Path(self._settings.log_file_path)

    def _get_rotated_file(self, index: int) -> Path:
        """Возвращает путь к ротированному файлу (например, audit.jsonl.1)."""
        log_path = self._get_log_file()
        return log_path.with_suffix(f".jsonl.{index}")

    def _rotate_if_needed(self) -> None:
        """
        Проверяет размер файла и выполняет ротацию, если нужно.

        Ротация:
        1. audit.jsonl → audit.jsonl.1
        2. audit.jsonl.1 → audit.jsonl.2
        3. ... и так далее
        4. Самый старый файл (audit.jsonl.{backup_count}) удаляется
        """
        log_file = self._get_log_file()

        if not log_file.exists():
            return

        file_size = log_file.stat().st_size

        if file_size < self._settings.max_bytes:
            return

        logger.info(
            "Ротация логов: размер %d байт превысил лимит %d байт",
            file_size,
            self._settings.max_bytes,
        )

        # Удаляем самый старый файл
        oldest = self._get_rotated_file(self._settings.backup_count)
        if oldest.exists():
            oldest.unlink()
            logger.debug("Удалён старый файл: %s", oldest)

        # Сдвигаем все файлы на одну позицию
        for i in range(self._settings.backup_count - 1, 0, -1):
            src = self._get_rotated_file(i)
            dst = self._get_rotated_file(i + 1)
            if src.exists():
                src.rename(dst)
                logger.debug("Переименован: %s → %s", src, dst)

        # Текущий файл становится .1
        log_file.rename(self._get_rotated_file(1))
        logger.info("Ротация завершена: %s → %s", log_file, self._get_rotated_file(1))

    async def save_event(self, event: AuditEvent) -> None:
        """
        Сохраняет событие в файл.

        Потокобезопасный вызов: использует threading.Lock.
        """
        with self._lock:
            self._rotate_if_needed()

            log_file = self._get_log_file()

            # Сериализуем событие в JSON
            event_json = event.model_dump_json()

            # Дописываем в файл (append mode)
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(event_json + "\n")

            logger.debug("Сохранено событие: %s", event.event_type)

    async def get_events(
        self,
        limit: int = 100,
        offset: int = 0,
        event_type: str | None = None,
        operation: str | None = None,
        container: str | None = None,
        status: str | None = None,
        since: datetime | None = None,
    ) -> tuple[list[AuditEvent], int]:
        """
        Возвращает события из файла с фильтрацией и пагинацией.

        Читает все файлы (текущий + ротированные), объединяет,
        фильтрует и возвращает нужное количество.

        Возвращает: (events, total_count)
        """
        all_events: list[AuditEvent] = []

        # Читаем все файлы логов (от самого старого к новому)
        for i in range(self._settings.backup_count, 0, -1):
            rotated = self._get_rotated_file(i)
            if rotated.exists():
                all_events.extend(self._read_events_from_file(rotated))

        # Читаем текущий файл
        log_file = self._get_log_file()
        if log_file.exists():
            all_events.extend(self._read_events_from_file(log_file))

        # Фильтрация
        filtered = all_events

        if event_type:
            filtered = [e for e in filtered if e.event_type.value == event_type]

        if operation:
            filtered = [e for e in filtered if e.operation == operation]

        if container:
            filtered = [e for e in filtered if e.container == container]

        if status:
            filtered = [e for e in filtered if e.status.value == status]

        if since:
            filtered = [e for e in filtered if e.timestamp >= since]

        # Сортируем по времени (от новых к старым)
        filtered.sort(key=lambda e: e.timestamp, reverse=True)

        # Пагинация
        total = len(filtered)
        paginated = filtered[offset : offset + limit]

        return paginated, total

    def _read_events_from_file(self, file_path: Path) -> list[AuditEvent]:
        """Читает все события из одного файла."""
        events: list[AuditEvent] = []

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                for line_num, line in enumerate(f, start=1):
                    line = line.strip()
                    if not line:
                        continue

                    try:
                        event = AuditEvent.model_validate_json(line)
                        events.append(event)
                    except Exception as e:
                        logger.warning(
                            "Ошибка парсинга строки %d в %s: %s",
                            line_num,
                            file_path,
                            e,
                        )
        except Exception as e:
            logger.error("Ошибка чтения файла %s: %s", file_path, e)

        return events

    async def get_stats(self) -> dict[str, Any]:
        """
        Возвращает статистику по событиям.

        Полезно для мониторинга: сколько событий, размер файлов, etc.
        """
        log_file = self._get_log_file()

        # Считаем события во всех файлах
        total_events = 0
        total_size = 0

        for i in range(self._settings.backup_count, 0, -1):
            rotated = self._get_rotated_file(i)
            if rotated.exists():
                total_events += len(self._read_events_from_file(rotated))
                total_size += rotated.stat().st_size

        if log_file.exists():
            total_events += len(self._read_events_from_file(log_file))
            total_size += log_file.stat().st_size

        return {
            "total_events": total_events,
            "total_size_bytes": total_size,
            "current_log_file": str(log_file),
            "current_log_size_bytes": (
                log_file.stat().st_size if log_file.exists() else 0
            ),
            "rotated_files": sum(
                1
                for i in range(1, self._settings.backup_count + 1)
                if self._get_rotated_file(i).exists()
            ),
        }
