# Vinted Auto-Publisher

Crea inserzioni Vinted dalle foto del telefono con AI.

Legge le foto da una cartella sincronizzata (Syncthing), usa Claude per analizzare i prodotti e generare inserzioni nello stesso stile delle tue esistenti, e le pubblica su Vinted via browser automation.

## Setup

```bash
cd vinted-publisher
python -m venv .venv && source .venv/bin/activate
pip install -e .
playwright install chromium
cp .env.example .env   # configura API key e percorsi
```

## Uso

```bash
# 1. Login su Vinted (una tantum — salva la sessione)
vinted login

# 2. Scarica le tue inserzioni come riferimento di stile
vinted fetch-style

# 3. Scansiona la cartella per nuovi prodotti e analizzali
vinted scan

# 4. Rivedi e approva le inserzioni generate
vinted preview

# 5. Pubblica (bozza di default)
vinted publish
vinted publish --auto-publish   # pubblica subito

# Comandi utili
vinted status                   # stato di tutti i prodotti
vinted reset <cartella>         # riprocessa un prodotto
```

## Struttura cartella sync

```
~/Sync/Vinted/
├── nike-hoodie/        # ogni cartella = un prodotto
│   ├── img1.jpg
│   ├── img2.jpg
│   └── img3.jpg
├── levis-jeans/
│   └── foto.jpg
```

Se non ci sono sottocartelle, ogni immagine nella root viene trattata come un prodotto singolo.

## Configurazione (.env)

| Variabile | Default | Descrizione |
|-----------|---------|-------------|
| `ANTHROPIC_API_KEY` | — | API key Claude |
| `SYNC_DIR` | `~/Sync/Vinted` | Cartella foto sincronizzata |
| `VINTED_DOMAIN` | `vinted.it` | Dominio Vinted |
| `DEFAULT_MODE` | `draft` | `draft` o `publish` |
| `STYLE_SAMPLE_SIZE` | `15` | Quante inserzioni scaricare per lo stile |

## Note

- I selettori del browser possono rompersi se Vinted cambia la UI — aggiorna `browser.py`
- Delay random tra le inserzioni per evitare rate limiting
- La sessione browser è persistente in `~/.vinted-publisher/browser-data/`
- Lo stato dei prodotti processati è in `~/.vinted-publisher/state.json`
