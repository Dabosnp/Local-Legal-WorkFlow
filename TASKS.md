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
- [ ] 7. `anonymizer`: anonimizza un testo con Rizzo PII, da solo
- [ ] 8. `litellm`: invia un testo di prova a un provider cloud
- [ ] 9. Flusso cloud in `core`: anonimizzazione e poi invio tramite `litellm`
- [ ] 10. Funzionalità aggiuntive di Open WebUI
