# Vinted Auto-Publisher

Gestisci, analizza con AI, pubblica e ripubblica le tue inserzioni Vinted da **Web App PWA** (smartphone/desktop via GitHub Pages + Tailscale) oppure da **CLI**.

Legge le foto da una cartella sincronizzata (Syncthing) o caricate direttamente dal telefono, usa **Gemini** per analizzare i capi e replicare lo stile delle tue inserzioni esistenti, e automatizza Vinted tramite **Playwright**.

## Architettura Web App + Oracle Cloud

- **Frontend PWA (`frontend/`)**: React + Vite + TypeScript + Tailwind CSS v4 + `vite-plugin-pwa`, pronto per il deploy automatico su **GitHub Pages** tramite `.github/workflows/pages.yml` (o servito localmente da `vinted web`).
- **Backend API (`vinted_publisher/web.py`)**: FastAPI + Uvicorn con autenticazione Bearer token, CORS + Private Network Access, upload diretto (con conversione automatica HEIC → JPEG), job persistenti in background con SSE live e supporto login remoto su `Xvfb` + `noVNC`.

Per la configurazione completa su **Oracle Cloud + Tailscale + GitHub Pages** leggi [DEPLOY_ORACLE.md](DEPLOY_ORACLE.md).

## Setup locale

```bash
cd vinted-publisher
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
playwright install chromium
cp .env.example .env   # configura GEMINI_API_KEY, WEB_API_TOKEN e percorsi
```

Per compilare il frontend localmente:

```bash
cd frontend
npm ci
npm run build
```

## Avvio Web App

```bash
# Avvia il backend FastAPI (e serve frontend/dist se compilato)
vinted web --host 127.0.0.1 --port 8765
```

## Uso da CLI

Tutti i comandi da terminale restano pienamente supportati e condividono lo stesso stato (`~/.vinted-publisher/`):

```bash
# 1. Login su Vinted (una tantum — salva la sessione)
vinted login

# 2. Scarica le tue inserzioni come riferimento di stile
vinted fetch-style

# 3. Scansiona la cartella per nuovi prodotti e analizzali con Gemini
vinted scan

# 4. Rivedi e approva le inserzioni generate
vinted preview

# 5. Pubblica (bozza di default)
vinted publish
vinted publish --auto-publish   # pubblica subito

# 6. Ripubblica gli annunci esistenti
vinted republish --headed --dry-run
vinted republish --headed

# Comandi utili
vinted status                   # stato di tutti i prodotti
vinted reset <cartella>         # riprocessa un prodotto
vinted web                      # avvia server API + web UI
```

## Struttura cartella sync

Ogni sottocartella dentro `~/Sync/Vinted/` rappresenta un prodotto e può chiamarsi:
- col **codice a barre** (EAN-13, ISBN, UPC, GS1), es. `8001234567890/`
- direttamente col **nome del prodotto**, es. `Sony WH-1000XM5 nero/`
- con un **codice modello/SKU o testo QR**, es. `DZ5485-612/` (per link QR completi con `https://...` puoi mettere un file `qr.txt` dentro la cartella con l'URL dentro)

```
~/Sync/Vinted/
├── 8001234567890/          # barcode EAN/ISBN
│   ├── img1.jpg
│   └── img2.jpg
├── Sony WH-1000XM5 nero/   # nome prodotto diretto
│   └── foto.jpg
├── nike-dunk/              # cartella con link QR in qr.txt
│   ├── qr.txt
│   └── foto.jpg
```

Se non ci sono sottocartelle, ogni immagine nella root viene trattata come un prodotto singolo. Le foto caricate dalla Web App vengono salvate automaticamente come nuove sottocartelle in `SYNC_DIR` (con conversione automatica HEIC → JPEG e salvataggio automatico di `qr.txt` se inserisci un link).

## Configurazione (.env)

| Variabile | Default | Descrizione |
|-----------|---------|-------------|
| `GEMINI_API_KEY` | — | API key Google Gemini |
| `SYNC_DIR` | `~/Sync/Vinted` | Cartella foto sincronizzata |
| `VINTED_DOMAIN` | `vinted.it` | Dominio Vinted |
| `DEFAULT_MODE` | `draft` | `draft` o `publish` |
| `STYLE_SAMPLE_SIZE` | `15` | Quante inserzioni scaricare per lo stile |
| `WEB_API_TOKEN` | — | Token Bearer richiesto dalla PWA remota |
| `ALLOWED_ORIGINS` | `https://cri5282.github.io,...` | Origini CORS consentite |
| `VINTED_HEADED` | `true` | Usa Chromium headed (con `Xvfb` su server Oracle) |
| `NOVNC_PUBLIC_URL` | — | URL opzionale noVNC su Tailscale per login remoto |

## Note

- I selettori del browser possono rompersi se Vinted cambia la UI — aggiorna `browser.py`
- Delay random tra le inserzioni per evitare rate limiting
- La sessione browser è persistente in `~/.vinted-publisher/browser-data/`
- Lo stato dei prodotti processati è in `~/.vinted-publisher/state.json`
- Gli screenshot delle bozze vengono salvati per singolo capo in `~/.vinted-publisher/draft-screenshots/`
