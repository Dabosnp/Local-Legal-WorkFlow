# 009 — Nessun permesso per fascicolo nell'MVP

Stato: Accettata
Data: 2026-11-09

## Contesto

Il TRD prevedeva un filtro dei fascicoli consentiti a ciascun utente (F-48, INV-8 originale) e endpoint "solo titolare". L'owner ha deciso che nell'MVP non c'è separazione per fascicolo o per utente: tutte le utenze Open WebUI vedono tutto l'archivio.

## Decisione

- Nell'MVP nessuna partizione: tutte le utenze Open WebUI vedono tutto l'archivio.
- L'identità dell'utente viene dagli header inoltrati da Open WebUI e serve al registro (F-20).
- Il core accetta richieste solo con una **chiave interna** posseduta da `webui` (solo `webui` e `core`): così gli header sono affidabili. Il meccanismo di consegna si decide nel piano del compose, con lo stesso criterio di ADR 002 (secret file, mai `env_file: .env`). La chiave interna è quella con cui `webui` si autentica come client OpenAI verso il core.
- Gli endpoint admin (`/rag/status`, `/rag/reindex`, `/audit/export`) richiedono il ruolo `admin` ricevuto negli header.
- **INV-8 riformulata**: "Il retrieval applica sempre il pre-filtro di accesso configurato nella query sull'indice, mai a posteriori; nell'MVP il filtro consente tutto (ADR 009). Gli endpoint amministrativi rispondono solo con chiave interna valida e ruolo admin Open WebUI."
- Percorso futuro: il pre-filtro resta il punto di estensione per F-48.

### Header di Open WebUI, verificati sul tag v0.13.3

Fonte: `backend/open_webui/env.py` (righe 999-1018), `utils/headers.py` (`include_user_info_headers`, `get_headers_and_cookies`) e `routers/openai.py` al tag `v0.13.3` (digest dell'immagine in ADR 005).

| Elemento | Esito |
|---|---|
| Variabile di abilitazione | `ENABLE_FORWARD_USER_INFO_HEADERS`, default **`False`**: va impostata a `true` |
| Header utente | `X-OpenWebUI-User-Name` (valore URL-encoded), `X-OpenWebUI-User-Id`, `X-OpenWebUI-User-Email`, `X-OpenWebUI-User-Role` |
| Altri header | `X-OpenWebUI-Chat-Id` (nella chat completion, se noto), `X-OpenWebUI-Message-Id` (nome definito in `env.py`), `X-OpenWebUI-Auth-Type` (`api_key` o `jwt`) |
| Nomi configurabili | Sì, con `FORWARD_USER_INFO_HEADER_USER_NAME`, `_USER_ID`, `_USER_EMAIL`, `_USER_ROLE`, `_AUTH_TYPE`, `FORWARD_SESSION_INFO_HEADER_CHAT_ID` e `_MESSAGE_ID` |
| Alternativa firmata | Con `FORWARD_USER_INFO_HEADER_JWT_SECRET` impostata, Open WebUI invia un solo JWT HS256 (`X-OpenWebUI-User-Jwt`, scadenza 300 s di default) al posto dei singoli header. Più robusta contro la falsificazione: da valutare nel piano del compose |
| Inoltro verso le connessioni OpenAI | Sì: `get_headers_and_cookies` (chiamata nel router OpenAI per l'elenco dei modelli e per `generate_chat_completion`) aggiunge gli header quando `ENABLE_FORWARD_USER_INFO_HEADERS` è vero e l'utente è noto; il chat id è aggiunto per le chat completion |

Limite: lettura del sorgente, non esecuzione. Un test di integrazione con Open WebUI reale deve confermare gli header (fase cloud).

### Specifica di `tests/security/test_rag_permissions.py`

- il pre-filtro di accesso è sempre invocato dal retrieval, anche quando consente tutto;
- richiesta senza chiave interna valida → 401;
- ruolo non `admin` su un endpoint admin → 403.

## Alternative considerate

- **Permessi per fascicolo subito (F-48)**: scartata dall'owner per l'MVP. F-48 e i rischi collegati nel PRD sono annotati come rinviati.
- **Fidarsi degli header senza chiave interna**: scartata, perché qualunque servizio sulla rete internal potrebbe falsificare l'identità.

## Conseguenze

- Gli admin di Open WebUI possono eseguire codice nelle Functions e quindi leggere la chiave interna: sono fiducia per costruzione nell'MVP.
- Un praticante vede tutti i fascicoli: rischio accettato dall'owner (voce di rischio del PRD annotata).
- Domanda aperta: chi può approvare le bozze (solo l'autore o chiunque) non è deciso; da decidere prima del piano cloud.

## Invarianti/requisiti toccati

INV-8 (rivista), F-20, F-48 (rinviato), F-50; TRD §2.1, §2.5, §2.6, §3.3, §4.1b, §9.
