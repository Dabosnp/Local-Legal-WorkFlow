# Task

Un task alla volta, nell'ordine indicato. Un task è chiuso solo quando il test è passato
e l'utente ha dato conferma.

Stato: `[ ]` da fare, `[~]` in corso, `[x]` confermato.

- [x] 1. `ollama`: risponde con un modello locale
- [x] 2. `open-webui`: chat con il modello locale su `localhost:3000`
- [x] 3. `core`: si inserisce tra Open WebUI e Ollama, senza altra logica
- [ ] 4. `embedder`: indicizza i documenti della cartella di archivio
- [ ] 5. RAG in `core`: le risposte usano i documenti dell'archivio
- [ ] 6. `anonymizer`: anonimizza un testo con Rizzo PII, da solo
- [ ] 7. `litellm`: invia un testo di prova a un provider cloud
- [ ] 8. Flusso cloud in `core`: anonimizzazione e poi invio tramite `litellm`
- [ ] 9. Funzionalità aggiuntive di Open WebUI
