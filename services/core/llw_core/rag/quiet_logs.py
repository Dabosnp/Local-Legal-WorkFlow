"""Silence third-party loggers and progress bars (plan 008, step 8, INV-5).

Docling, Hugging Face, PyTorch and LanceDB may log file names, paths or text on error: nothing of
theirs reaches the logs. Only the JSON events of this project do.
"""

import logging
import os

NOISY_LOGGERS = (
    "docling",
    "docling_core",
    "docling_parse",
    "docling_ibm_models",
    "PIL",
    "pypdfium2",
    "lancedb",
    "lance",
    "torch",
    "transformers",
    "huggingface_hub",
    "urllib3",
    "filelock",
    "pylance",
    "pyarrow",
)


def silence_third_party() -> None:
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "critical")
    os.environ.setdefault("TQDM_DISABLE", "1")
    for name in NOISY_LOGGERS:
        logger = logging.getLogger(name)
        logger.setLevel(logging.CRITICAL)
        logger.propagate = False
        logger.handlers = [logging.NullHandler()]
