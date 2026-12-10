"""The four virtual models exposed to Open WebUI (TRD 2.1, plan 009 D10)."""

from enum import StrEnum

CREATED = 1_767_225_600  # constant: the catalogue is static


class VirtualModel(StrEnum):
    STUDIO_LOCALE = "studio-locale"
    ARCHIVIO_LOCALE = "archivio-locale"
    STUDIO_CLOUD_ANONIMIZZATO = "studio-cloud-anonimizzato"
    ARCHIVIO_CLOUD_ANONIMIZZATO = "archivio-cloud-anonimizzato"


def resolve(name: str) -> VirtualModel | None:
    try:
        return VirtualModel(name)
    except ValueError:
        return None
