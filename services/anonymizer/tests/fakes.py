"""Fake NER backends and an app factory for the endpoint tests (no torch, no weights)."""

from __future__ import annotations

import re
import threading

from fastapi import FastAPI

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.main import create_app
from llw_anonymizer.ner import NerBackend, NerError
from llw_anonymizer.settings import Settings


class FakeBackend:
    """Marks every occurrence of the given values with the given type."""

    def __init__(self, values: dict[str, EntityType] | None = None) -> None:
        self.values = values or {}
        self.calls = 0

    def predict(self, text: str) -> list[Span]:
        self.calls += 1
        spans = []
        for value, type_ in self.values.items():
            for match in re.finditer(re.escape(value), text):
                spans.append(Span(type_, match.start(), match.end(), 0.95, "model"))
        return spans


class FailingBackend:
    def predict(self, text: str) -> list[Span]:
        raise NerError()


class SlowBackend:
    """Blocks until released, to exercise timeout and busy (tests release it in a ``finally``)."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.started = threading.Event()

    def predict(self, text: str) -> list[Span]:
        self.started.set()
        self.release.wait()
        return []


class OutOfTextBackend:
    def predict(self, text: str) -> list[Span]:
        return [Span(EntityType.PERSONA, 0, len(text) + 3, 0.9, "model")]


def make_app(
    backend: NerBackend | None,
    timeout_s: float = 5.0,
    max_chars: int = 60_000,
    concurrency: int = 1,
) -> FastAPI:
    """App whose model load returns ``backend`` (or fails when ``None``), synchronously."""
    settings = Settings(
        model_dir="unused",
        analyze_timeout_s=timeout_s,
        max_chars=max_chars,
        concurrency=concurrency,
    )

    def loader(_: Settings) -> NerBackend:
        if backend is None:
            raise NerError()
        return backend

    return create_app(settings=settings, backend_loader=loader, load_in_background=False)
