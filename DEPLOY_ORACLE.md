# Deploy su Oracle Cloud + GitHub Pages (via Tailscale)

Questa guida descrive come tenere il backend di `vinted-publisher` sempre attivo sul tuo server **Oracle Cloud** (Ubuntu ARM/x86) e usare la PWA da smartphone o desktop hostata su **GitHub Pages** (`https://cri5282.github.io/...`) in totale sicurezza tramite **Tailscale**.

> **Aggiornamento architetturale (consigliato):** Vinted blocca strutturalmente gli IP datacenter di Oracle Cloud. Oggi **Oracle gestisce solo Armadio, Syncthing, barcode, foto e Gemini AI** (zero richieste verso Vinted), mentre **Pubblica, Ripubblica e Stile AI girano direttamente nel browser del tuo PC** tramite l'estensione Chrome/Edge in `extension/` (scaricabile dalla PWA).
> Di conseguenza **non serve più fare login su Vinted da Oracle**, né installare/tenere attivi `xvfb`, `x11vnc`, `novnc` o Playwright sul server (puoi spegnere `xvfb@ubuntu.service` per risparmiare RAM; restano solo `vinted-web@ubuntu.service` e `tailscale funnel`).

---

## 1. Preparazione del server Oracle

### Dipendenze di sistema (opzionali per uso locale)
Installa `xvfb` e `x11vnc`/`novnc` **solo** se prevedi di usare Playwright in locale su una macchina residenziale (non necessario su Oracle Cloud):

```bash
sudo apt-get update
sudo apt-get install -y xvfb x11vnc novnc websockify
```

### Installazione del progetto Python
```bash
cd ~/vinted-publisher
git pull
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
playwright install chromium
playwright install-deps chromium
```

### Configurazione `.env`
Genera un token API segreto e configura `.env` (non committarlo mai):

```bash
cp .env.example .env
python3 -c "import secrets; print('WEB_API_TOKEN=' + secrets.token_urlsafe(32))"
```

Esempio di `.env` sul server Oracle:
```dotenv
GEMINI_API_KEY=AIza...
VINTED_DOMAIN=vinted.it
SYNC_DIR=~/Sync/Vinted
DEFAULT_MODE=draft
STYLE_SAMPLE_SIZE=15

WEB_API_TOKEN=<incolla-il-token-generato>
ALLOWED_ORIGINS=https://cri5282.github.io,http://localhost:5173,http://127.0.0.1:8765
VINTED_HEADED=true
VNC_PORT=5900
NOVNC_PORT=6080
# Opzionale: se esponi noVNC anche su tailscale serve --https=6080
NOVNC_PUBLIC_URL=
```

---

## 2. Servizi `systemd` su Oracle (sempre attivi 24/7)

Sostituisci `ubuntu` (o il tuo utente Linux su Oracle, es. `cri5282`) nei comandi sotto:

```bash
sudo cp deploy/oracle/xvfb.service /etc/systemd/system/xvfb@.service
sudo cp deploy/oracle/vinted-web.service /etc/systemd/system/vinted-web@.service
sudo systemctl daemon-reload
sudo systemctl enable --now xvfb@$USER.service
sudo systemctl enable --now vinted-web@$USER.service
```

Controllo stato e log:
```bash
systemctl status xvfb@$USER vinted-web@$USER
journalctl -u vinted-web@$USER -f
```

---

## 3. Esporre il backend in HTTPS privato con `tailscale serve`

Siccome GitHub Pages è servito in **HTTPS**, i browser bloccano chiamate verso `http://100.x.y.z:8765` (Mixed Content). Con **`tailscale serve`** ottieni un certificato HTTPS valido visibile **solo dentro la tua tailnet**, senza aprire alcuna porta sul firewall Oracle:

```bash
# Abilita HTTPS su Tailscale (se non già attivo nella Admin Console → DNS → HTTPS Certificates)
tailscale serve --bg http://127.0.0.1:8765
tailscale serve status
```

Otterrai un indirizzo del tipo:
```
https://<nome-server-oracle>.<tailnet>.ts.net
```

### Opzionale: esporre noVNC per il login remoto dal telefono
Se vuoi aprire la schermata `noVNC` direttamente dal telefono quando clicchi **Avvia browser di login** nella sezione *Server*:

```bash
tailscale serve --bg --https=6080 http://127.0.0.1:6080
```
E imposta in `.env`:
```dotenv
NOVNC_PUBLIC_URL=https://<nome-server-oracle>.<tailnet>.ts.net:6080/vnc.html?autoconnect=1&resize=scale
```
Poi riavvia `sudo systemctl restart vinted-web@$USER`.
Nota: `x11vnc` e `websockify` restano **spenti** di default e vengono avviati solo on-demand mentre fai il login, per poi spegnersi automaticamente appena clicchi *Ho completato il login*.

---

## 4. Attivare GitHub Pages

1. Su GitHub vai in **Settings → Pages** e imposta **Source: GitHub Actions**.
2. *(Opzionale)* In **Settings → Secrets and variables → Actions → Variables**, puoi aggiungere:
   - `VITE_API_BASE_URL` = `https://<nome-server-oracle>.<tailnet>.ts.net` (solo l'URL, **mai** il token!).
   - Se non lo imposti, puoi comunque inserirlo dalla schermata *Imposta server* nella PWA.
3. Al push su `main` il workflow `.github/workflows/pages.yml` pubblica la PWA su:
   `https://cri5282.github.io/vinted-publisher/`

> **Nota su repo privata vs pubblica:** GitHub Pages sulle repository **private** richiede GitHub Pro / Team. Se `vinted-publisher` resta privata con account Free, hai due opzioni:
> - usare direttamente la PWA servita dal server Oracle via Tailscale (`npm run build` in `frontend/` e apri `https://<oracle>.<tailnet>.ts.net`), **oppure**
> - pubblicare la sola cartella `frontend/` in una repo pubblica dedicata (non contiene chiavi né dati personali; l'URL e il token si inseriscono solo in `localStorage` sul tuo dispositivo).

---

## 5. Primo collegamento dal telefono (PWA)

1. Attiva **Tailscale** sullo smartphone.
2. Apri `https://cri5282.github.io/vinted-publisher/` (o l'URL `ts.net` di Oracle) e aggiungila alla schermata Home ("Installa app" / "Aggiungi a Home").
3. Tocca **Imposta server**, inserisci:
   - **URL HTTPS del server Oracle**: `https://<nome-server-oracle>.<tailnet>.ts.net`
   - **Token API**: il valore di `WEB_API_TOKEN` dal `.env` del server
4. Premi **Verifica connessione** e poi **Salva e collega**.
