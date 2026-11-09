# 003 — Cifratura delle tabelle sensibili di SQLite

Stato: Accettata
Data: 2026-11-09

## Contesto

Il `core` conserva in SQLite dati sensibili: la tabella di corrispondenza pseudonimo-reale, le entità delle bozze, il registro (TRD §1.2, §2.1). Il TRD lasciava aperta la scelta tra SQLCipher e cifratura applicativa. Il rischio di supply chain è nel PRD §9.

## Decisione

Si adotta la **cifratura applicativa** con la libreria `cryptography` (PyCA), versione fissata `==50.0.2`, e `sqlite3` standard.

Confronto (fonte: PyPI JSON, `https://pypi.org/pypi/<pacchetto>/json`, letto il 2026-11-09):

| Aspetto | `sqlcipher3-binary` | `cryptography` |
|---|---|---|
| Ultima versione e data | 0.6.0, 2025-12-31 | 50.0.2, 2026-09-30 |
| Wheel cp312 manylinux x86_64 | Sì | Sì (abi3, manylinux 2014 e 2_28) |
| Wheel cp312 manylinux aarch64 | **No**: l'unica wheel cp312 è x86_64 | Sì |
| Licenza | Binding: MIT (campo `license` di PyPI). Licenza di SQLCipher Community: da verificare (https://github.com/sqlcipher/sqlcipher/blob/master/LICENSE.txt) | `Apache-2.0 OR BSD-3-Clause` (`License-Expression`, verificata anche con `importlib.metadata`) |
| OpenSSL incluso | Da verificare (README di https://github.com/coleifer/sqlcipher3); un binario con crittografia incorporata andrebbe aggiornato a ogni CVE | Wheel con OpenSSL incorporato mantenuta da PyCA |
| Maintainer | Un autore (Charles Leifer), progetto personale | PyCA, più maintainer |
| Tipi per `mypy --strict` | Nessuno stub né classificatore di tipizzazione sul pacchetto; il riassunto PyPI parla di "SQLCipher 3.x" (da verificare) | Tipizzata, `mypy --strict` passa |

Motivi della scelta:

- catena di fornitura più piccola e mantenuta;
- `sqlite3` standard e tipizzato;
- nessun binario con OpenSSL incorporato da aggiornare per il database;
- il testo in chiaro non arriva mai a SQLite, quindi non può finire in WAL, journal o file temporanei (verificato dal test sul file del DB).

**Regola:** ogni colonna che può contenere valori reali o testo originale dell'utente è cifrata (ad esempio i valori reali della tabella di corrispondenza e le entità delle bozze). L'elenco definitivo arriva nel piano dello schema.

### Prototipo (`services/core/storage/field_cipher.py`)

- `load_key(path)`: il file contiene la codifica base64 di 32 byte; BOM, spazi e CR/LF sono ignorati; lunghezza o base64 errati sollevano `KeyFileError` senza il valore.
- `FieldCipher(master_key)`: HKDF-SHA256 deriva due chiavi separate (`info=b"llw/field-enc/v1"` e `b"llw/blind-index/v1"`).
- `encrypt(plaintext, *, aad)` produce `b"\x01" + nonce(12) + ciphertext||tag` con AES-256-GCM; `decrypt` solleva `DecryptionError` (messaggio generico) per byte alterato, AAD, chiave o versione errati.
- `blind_index(value, *, context)`: HMAC-SHA256 per le ricerche per uguaglianza, separato per contesto.
- `repr` oscurato.

Il file chiave si genera con `python -c "import secrets,base64;print(base64.b64encode(secrets.token_bytes(32)).decode())"`, si scrive in `secrets/audit_db_key` (senza BOM, stessa cura di ADR 002) e si punta con `AUDIT_DB_KEY_FILE`. La rotazione è fuori perimetro, ma il byte di versione la rende possibile.

## Alternative considerate

- **SQLCipher via `sqlcipher3-binary`**: cifra tutto il file, ma vedi la tabella (manutenzione singola, nessuna wheel aarch64, tipi assenti, binario da aggiornare).
- **Cifratura del volume o del disco** (BitLocker): complementare, non sostitutiva; è una domanda aperta per `docs/operations.md`.

## Conseguenze

- Metadati e colonne non sensibili restano in chiaro.
- Le ricerche per uguaglianza richiedono un blind index.
- Serve disciplina sulle colonne: una colonna sensibile dimenticata non è cifrata. Va coperta con test nello schema futuro.
- L'indice LanceDB (volume `rag-index`) e il disco WSL2 **non sono cifrati** da questa ADR: testo estratto e percorsi, che contengono nomi di clienti, restano in chiaro a riposo (NF-14 garantisce solo "mai fuori dal PC"). BitLocker è una domanda aperta.

## Invarianti/requisiti toccati

INV-4, INV-5 (nessun testo in chiaro nei log e nel registro, per quanto riguarda l'archiviazione), NF-02, TRD §1.2, §2.1.
