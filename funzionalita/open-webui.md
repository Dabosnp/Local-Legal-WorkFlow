# open-webui — Funzionalità da aggiungere

## Stato attuale

### Interruttore "Tutto l'archivio"

Filter di Open WebUI con interruttore: `services/open-webui/functions/tutto_l_archivio.py`.
Spento (normale): se la chat nomina un fascicolo, la ricerca resta in quel fascicolo. Acceso: la
ricerca va su tutto l'archivio e in fondo alla risposta compare "Ricerca in tutto l'archivio".
In chat l'interruttore compare sotto la casella di testo o nel menu Integrazioni.

### Installazione automatica delle funzioni

A ogni avvio del container, `services/open-webui/install_functions.py` installa o aggiorna tutte
le funzioni di `services/open-webui/functions/`, attive e globali. Usa il codice interno di
Open WebUI: va ricontrollato quando si aggiorna la versione dell'immagine.

Verifica: `docker compose logs open-webui | grep install_functions`

## Da aggiungere

- **Conferma d'invio al cloud:** anteprima del testo anonimizzato con il tasto per inviarlo.
- **Sincronizza archivio:** tasto che avvia subito l'indicizzazione dei documenti nuovi e mostra
  quando ha finito.
