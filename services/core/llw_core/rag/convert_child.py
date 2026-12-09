"""Conversion child: reads one JSON request per line on stdin, answers on a private pipe.

Run as ``python -m llw_core.rag.convert_child``. Anything the libraries print goes to stderr
(DEVNULL for the parent): the protocol channel is a duplicate of the original stdout.
"""

import dataclasses
import json
import os
import sys
from pathlib import Path

from llw_core.rag.convert import convert_file
from llw_core.rag.errors import DocError, DocProcessingError
from llw_core.rag.quiet_logs import silence_third_party
from llw_core.rag.settings import RagSettings


def main(argv: list[str]) -> int:
    silence_third_party()
    channel = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # stray prints of third-party code end up on stderr
    settings = RagSettings()
    import torch

    torch.set_num_threads(settings.rag_num_threads)
    ocr = "--no-ocr" not in argv
    for line in sys.stdin:
        request = json.loads(line)
        try:
            parsed = convert_file(Path(request["path"]), settings, ocr_enabled=ocr)
            reply: dict[str, object] = {
                "status": "ok",
                "file_type": parsed.file_type,
                "pages": parsed.pages,
                "blocks": [dataclasses.asdict(b) for b in parsed.blocks],
                "ocr": parsed.ocr,
                "low_text": parsed.low_text,
                "document_json": parsed.document_json,
            }
        except DocProcessingError as exc:
            reply = {"status": "error", "code": exc.code.value}
        except Exception:
            reply = {"status": "error", "code": DocError.CONVERSION_FAILED.value}
        channel.write((json.dumps(reply) + "\n").encode("utf-8"))
        channel.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
