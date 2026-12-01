"""PyTorch/transformers backend: the only module that imports ``torch`` and ``transformers``.

Imported lazily with ``importlib`` (plan 006, R11), so the service and the security tests can
import ``llw_anonymizer.main`` without torch. Weights are local only (``local_files_only``,
``HF_HUB_OFFLINE``), safetensors only, no remote code, and their SHA-256 are checked against
``model.lock.json`` before loading (D15). Every internal error becomes ``NerError()`` without
message or cause; nothing here logs or prints.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.ner import NerError
from llw_anonymizer.ner.labels import LabelMap
from llw_anonymizer.ner.postprocess import DEFAULT_THRESHOLDS, TokenPrediction, to_spans
from llw_anonymizer.ner.windows import merge, plan_windows
from llw_anonymizer.weights import DEFAULT_LOCK, ModelLock, load_lock, verify_dir


class HfBackend:
    def __init__(
        self,
        torch: Any,
        tokenizer: Any,
        model: Any,
        lock: ModelLock,
        thresholds: Mapping[EntityType, float],
    ) -> None:
        self._torch = torch
        self._tokenizer = tokenizer
        self._model = model
        self._lock = lock
        self._labels = LabelMap.from_lock(lock.labels, lock.address_context)
        self._id2label: dict[int, str] = {int(k): str(v) for k, v in model.config.id2label.items()}
        self._thresholds = dict(thresholds)
        with_special = tokenizer("a", add_special_tokens=True)["input_ids"]
        plain = tokenizer("a", add_special_tokens=False)["input_ids"]
        index = _find(with_special, plain)
        self._prefix: list[int] = list(with_special[:index])
        self._suffix: list[int] = list(with_special[index + len(plain) :])
        self._size = lock.max_length - len(self._prefix) - len(self._suffix)

    def __repr__(self) -> str:
        return "HfBackend()"

    def _window_predictions(self, ids: Sequence[int]) -> list[tuple[str, float]]:
        torch = self._torch
        input_ids = torch.tensor([self._prefix + list(ids) + self._suffix])
        attention = torch.ones_like(input_ids)
        with torch.inference_mode():
            logits = self._model(input_ids=input_ids, attention_mask=attention).logits[0]
            probabilities = torch.softmax(logits, dim=-1)
            best, labels = probabilities.max(dim=-1)
        first = len(self._prefix)
        last = first + len(ids)
        return [(self._id2label[int(labels[i])], float(best[i])) for i in range(first, last)]

    def predict(self, text: str) -> list[Span]:
        try:
            if not text.strip():
                return []
            encoding = self._tokenizer(
                text, add_special_tokens=False, return_offsets_mapping=True, truncation=False
            )
            ids: list[int] = list(encoding["input_ids"])
            offsets: list[tuple[int, int]] = [tuple(o) for o in encoding["offset_mapping"]]
            windows = plan_windows(len(ids), self._size, self._lock.stride)
            per_window = [self._window_predictions(ids[s:e]) for s, e in windows]
            merged = merge(len(ids), windows, per_window)
            tokens = [
                TokenPrediction(start, end, label, score)
                for (start, end), (label, score) in zip(offsets, merged, strict=True)
            ]
            return to_spans(text, tokens, self._labels, self._thresholds)
        except Exception:
            raise NerError() from None


def _find(haystack: Sequence[int], needle: Sequence[int]) -> int:
    for index in range(len(haystack) - len(needle) + 1):
        if list(haystack[index : index + len(needle)]) == list(needle):
            return index
    raise ValueError("token speciali non riconosciuti")


def effective_threads(requested: int) -> int:
    """Never more PyTorch threads than the processors the container sees."""
    return max(1, min(requested, os.cpu_count() or requested))


def load(
    model_dir: str | Path,
    num_threads: int = 12,
    lock_path: Path = DEFAULT_LOCK,
    thresholds: Mapping[EntityType, float] = DEFAULT_THRESHOLDS,
) -> HfBackend:
    """Check the weights against the lock, then load tokenizer and model from ``model_dir``."""
    try:
        directory = Path(model_dir)
        lock = load_lock(lock_path)
        if verify_dir(directory, lock):
            raise NerError()
        import torch
        import transformers

        transformers.utils.logging.set_verbosity_error()  # type: ignore[no-untyped-call]
        transformers.utils.logging.disable_progress_bar()  # type: ignore[no-untyped-call]
        torch.set_num_threads(effective_threads(num_threads))
        tokenizer = transformers.AutoTokenizer.from_pretrained(directory, local_files_only=True)
        model = transformers.AutoModelForTokenClassification.from_pretrained(
            directory, local_files_only=True, use_safetensors=True, trust_remote_code=False
        )
        model.eval()
        return HfBackend(torch, tokenizer, model, lock, thresholds)
    except Exception:
        raise NerError() from None
