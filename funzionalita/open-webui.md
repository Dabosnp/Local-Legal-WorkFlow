# open-webui — Funzionalità da aggiungere

## Stato attuale

### Interruttore "Tutto l'archivio"

Filter di Open WebUI con interruttore: `services/open-webui/functions/tutto_l_archivio.py`.
Spento (normale): se la chat nomina un fascicolo, la ricerca resta in quel fascicolo. Acceso: la
ricerca va su tutto l'archivio e in fondo alla risposta compare "Ricerca in tutto l'archivio".
In chat l'interruttore compare sotto la casella di testo o nel menu Integrazioni.

### Conferma d'invio al cloud

Filter sempre attivo: `services/open-webui/functions/conferma_cloud.py`. Con il modello
`cloud-anonimizzato` chiede a `core` l'anteprima e la mostra in una finestra di conferma con il
testo anonimizzato che uscirà. Solo se l'utente conferma, la richiesta parte con il codice di
conferma. Annullando, o se la finestra scade, la chat mostra "Invio al cloud annullato".

### Pulsante "Sincronizza archivio"

Action di Open WebUI: `services/open-webui/functions/sincronizza_archivio.py`. Il pulsante sta
nella barra sotto i messaggi della chat. Chiama l'embedder, mostra "Sincronizzazione in corso…"
e poi il riepilogo: nuovi o aggiornati, rimossi, file senza testo e non riusciti.

### Installazione automatica delle funzioni

A ogni avvio del container, `services/open-webui/install_functions.py` installa o aggiorna tutte
le funzioni di `services/open-webui/functions/`, attive e globali. Usa il codice interno di
Open WebUI: va ricontrollato quando si aggiorna la versione dell'immagine.

Verifica: `docker compose logs open-webui | grep install_functions`

## Da aggiungere

