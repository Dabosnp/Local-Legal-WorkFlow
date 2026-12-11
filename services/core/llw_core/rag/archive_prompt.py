"""Fixed prompt of `archivio-locale` and the context message (plan 009, step 10; D5, D7).

``ARCHIVE_SYSTEM_PROMPT`` is a constant: never interpolated, never logged. Passages enter the
model in a separate message with a fixed header and ``[Sn]`` labels. File names and paths do not:
the model does not need them and the core adds the sources itself (INV-9).
"""

from collections.abc import Sequence
from typing import Final, Protocol

from llw_core.rag.citations import neutralize_markers


class _Labelled(Protocol):
    @property
    def label(self) -> str: ...

    @property
    def text(self) -> str: ...


ARCHIVE_SYSTEM_PROMPT: Final = (
    "Sei l'assistente locale dello studio e rispondi alle domande sull'archivio dei documenti "
    "dello studio. Usa solo i brani numerati che ti vengono forniti, nella forma [S1], [S2] e "
    "così via. Dopo ogni affermazione che deriva da un brano scrivi il suo riferimento tra "
    "parentesi quadre, per esempio [S1] oppure [S1][S3]. Non inventare riferimenti e non citare "
    "brani che non ti sono stati forniti. Se i brani non bastano per rispondere, dillo "
    "esplicitamente e non completare con conoscenze tue. "
    "Esempio di risposta corretta: «Il canone è di mille euro al mese [S1]. Il contratto dura "
    "sei anni [S2].» Ogni riferimento è una sigla tra parentesi quadre, mai un numero da solo "
    "e mai una sigla senza parentesi. "
    "Rispondi in italiano, salvo diversa richiesta. "
    "Non presentare come certe informazioni giuridiche che non puoi verificare: indica "
    "quando una risposta va controllata sui documenti."
)

# Fixed reminder after the question (plan 010, D13): never interpolated with data.
QUESTION_REMINDER: Final = (
    "\n\n(Rispondi solo con i brani forniti e cita ogni affermazione con [S1], [S2]… come "
    "nell'esempio.)"
)

CONTEXT_PART_HEADER: Final = "Brani dell'archivio dello studio:\n\n"


def build_context_message(passages: Sequence[_Labelled]) -> str:
    """Passages as ``[Sn]`` plus text, the only form in which the model sees them.

    Citation-like markers inside a passage are neutralized (brackets become parentheses): the
    only markers the model sees are the labels written here.
    """
    return CONTEXT_PART_HEADER + "\n\n".join(
        f"[{p.label}]\n{neutralize_markers(p.text)}" for p in passages
    )
