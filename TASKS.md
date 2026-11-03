# Task

Un task alla volta, nell'ordine indicato. Un task è chiuso solo quando il test è passato
e l'utente ha dato conferma.

Stato: `[ ]` da fare, `[~]` in corso, `[x]` confermato.

- [x] 1. `ollama`: risponde con un modello locale
- [x] 2. `open-webui`: chat con il modello locale su `localhost:3000`
- [x] 3. `core`: si inserisce tra Open WebUI e Ollama, senza altra logica
- [x] 4. `embedder`: indicizza i documenti della cartella di archivio
- [x] 5. RAG in `core`: le risposte usano i documenti dell'archivio
- [x] 6. Fonti in `core`: file e pagina aggiunti dai dati dell'indice, non dal modello
- [x] 7. `anonymizer`: anonimizza un testo con Rizzo PII, da solo
- [x] 8. `litellm`: invia un testo di prova a un provider cloud
- [x] 9. Flusso cloud in `core`: anonimizzazione e poi invio tramite `litellm`
- [x] 10. `embedder`: indicizza le email `.eml` dell'archivio
- [x] 11. `embedder`: salva nell'indice il fascicolo (sottocartella di primo livello) di ogni documento
- [x] 12. RAG in `core`: se la chat cita un fascicolo, la ricerca resta in quella cartella
- [ ] 13. `open-webui`: attiva e disattiva la ricerca sul singolo fascicolo
- [ ] 14. Flusso cloud: anteprima del testo anonimizzato e invio solo dopo conferma
- [ ] 15. `open-webui`: tasto per sincronizzare subito l'archivio
- [ ] 16. Altre funzionalità aggiuntive di Open WebUI
