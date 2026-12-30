# Guardaroba — Compilatore Vinted (Estensione Chrome / Edge)

Estensione leggera (Manifest V3, zero build step) che legge gli annunci preparati dal tuo server Oracle e compila automaticamente foto e campi dentro il modulo **Vendi** di `vinted.it` **direttamente nel tuo browser già loggato**, evitando blocchi da IP datacenter.

> **Importante:** l'estensione **non clicca mai** sul pulsante **Carica / Pubblica** di Vinted. La revisione finale e l'invio restano sempre a te.

## Installazione su Windows (Chrome o Edge)

1. Scarica `vinted-extension.zip` dalla scheda **Pubblica** della PWA Guardaroba (oppure copia questa cartella `extension/`).
2. Estrai lo `.zip` in una cartella stabile (es. `Documenti\vinted-guardaroba-extension`).
3. Apri `chrome://extensions` (o `edge://extensions`).
4. Attiva **Modalità sviluppatore** (in alto a destra).
5. Clicca **Carica estensione non pacchettizzata** e seleziona la cartella estratta (quella che contiene `manifest.json`).

## Collegamento automatico al server Oracle

Non serve reincollare URL e token: **apri la PWA Guardaroba** già collegata al tuo server e l'estensione riceverà la configurazione automaticamente.
In alternativa puoi inserirli manualmente cliccando l'icona dell'estensione → **Impostazioni**.

## Come usarla

1. Prepara e approva gli annunci nella PWA Guardaroba (foto, barcode, Gemini, Omologa).
2. Apri https://www.vinted.it/items/new (oppure clicca **Compila su Vinted** direttamente da un articolo in **Pubblica**, o dall'icona dell'estensione).
3. Il pannello laterale **Guardaroba** in alto a destra carica foto ottimizzate, titolo, descrizione, categoria, marca, taglia, condizioni, colore, materiale e prezzo.
4. Controlla visivamente i campi (eventuali campi da completare a mano sono evidenziati in ambra) e clicca **Carica** su Vinted.
5. Appena Vinted apre la pagina dell'annuncio pubblicato (`/items/<id>`), l'estensione **segna automaticamente l'articolo come `Pubblicato`** nell'Armadio salvandone il link.
