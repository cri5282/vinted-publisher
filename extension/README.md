# Guardaroba — Compilatore Vinted (Estensione Chrome / Edge `v0.3.1`)

Estensione leggera (Manifest V3, zero build step) che esegue **tutte** le operazioni verso `vinted.it` direttamente nel tuo browser già loggato (IP normale di casa), evitando blocchi da IP datacenter di Oracle Cloud.

> **Sicurezza e controllo:** l'estensione **non clicca mai** automaticamente su **Carica**, **Cancella** o **Elimina**. Tutti i clic finali restano sempre a te.

## Installazione / Aggiornamento su Windows (Chrome o Edge)

1. Scarica `vinted-extension.zip` dalla scheda **Pubblica** o **Server** della PWA Guardaroba.
2. Estrai lo `.zip` in una cartella stabile (es. `Documenti\vinted-guardaroba-extension`, sovrascrivendo i file se stai aggiornando).
3. Apri `chrome://extensions` (o `edge://extensions`), attiva **Modalità sviluppatore**.
4. Prima installazione: **Carica estensione non pacchettizzata** → scegli la cartella estratta (quella che contiene `manifest.json`).
   Aggiornamento: clicca l'icona **Ricarica** sulla scheda dell'estensione e verifica la versione **`0.3.1`**.

## Funzioni incluse

1. **Pubblica nuovi annunci dall'Armadio**
   - Apri https://www.vinted.it/items/new (o clicca **Compila su Vinted** nella PWA).
   - Allega foto ottimizzate, titolo, descrizione, categoria, marca, taglia, condizioni, colore, materiale e prezzo.
   - Controlla e premi **Carica** → l'articolo passa automaticamente a **Pubblicato** su Oracle.

2. **Ripubblica assistito (singolo o coda dal guardaroba)**
   - **Singolo:** apri un *tuo* annuncio su `vinted.it/items/<id>` → clicca **Ripubblica questo annuncio** in alto a destra.
   - **Coda:** apri il *tuo* profilo `vinted.it/member/<id>` → pannello **Guardaroba · Ripubblica / Stile** → spunta gli annunci (venduti e riservati vengono esclusi) e clicca **Ripubblica selezionati**.
   - Per ogni articolo: compila `/items/new` con foto originali e ID esatti di categoria/marca → premi **Carica** → apri il vecchio annuncio dal link diretto e premi **Cancella** → passa automaticamente al **Prossimo in coda**.

3. **Aggiorna Stile AI**
   - Dal tuo profilo `vinted.it/member/<id>`, apri la scheda **Stile AI** del pannello e clicca **Sincronizza stile su Oracle** (fino a 15 annunci recenti inviati a Gemini via `PUT /api/style`).

## Collegamento automatico al server Oracle

Apri la PWA Guardaroba già collegata al tuo server: URL, token API e (dopo la prima visita al tuo profilo Vinted) anche il link del guardaroba si sincronizzano automaticamente.
