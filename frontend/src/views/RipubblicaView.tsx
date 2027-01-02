import { useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  ExternalLink,
  Puzzle,
  RotateCw,
} from "lucide-react";
import {
  getInstalledExtensionVersion,
  isExtensionUpToDate,
  loadVintedProfileUrl,
  MIN_EXTENSION_VERSION,
  saveVintedProfileUrl,
} from "../utils";

const DEFAULT_VINTED_URL = "https://www.vinted.it";

function cleanBaseUrl(raw: string): string {
  return raw.trim().replace(/#.*$/, "");
}

function isVintedProfileUrl(raw: string): boolean {
  const clean = cleanBaseUrl(raw);
  return /^https:\/\/(?:www\.)?vinted\.[a-z.]+\/member\/[^/?#]+/i.test(clean);
}

export function RipubblicaView() {
  const [extVersion, setExtVersion] = useState<string>(() => getInstalledExtensionVersion());
  const [profileUrl, setProfileUrl] = useState<string>(() => loadVintedProfileUrl());

  const extUpToDate = isExtensionUpToDate(extVersion);
  const validProfile = isVintedProfileUrl(profileUrl);
  const launchUrl = validProfile
    ? `${cleanBaseUrl(profileUrl)}#vp_action=republish`
    : DEFAULT_VINTED_URL;

  useEffect(() => {
    const syncExt = () => setExtVersion(getInstalledExtensionVersion());
    syncExt();
    const timer = window.setTimeout(syncExt, 600);

    const onProfileUpdated = (ev: Event) => {
      const detail = (ev as CustomEvent<{ url?: string }>).detail;
      const next = (detail?.url || loadVintedProfileUrl()).trim();
      if (next) setProfileUrl(next);
    };
    window.addEventListener("vp-profile-updated", onProfileUpdated);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("vp-profile-updated", onProfileUpdated);
    };
  }, []);

  function handleProfileChange(val: string) {
    setProfileUrl(val);
    saveVintedProfileUrl(val);
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="font-display text-3xl font-extrabold leading-tight sm:text-4xl">
          Ripubblica dal tuo browser PC
        </h1>
        <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--muted)" }}>
          Riporta in cima i tuoi annunci direttamente dal tuo Chrome / Edge già loggato su Vinted (zero blocchi IP Oracle).
        </p>
      </header>

      <div className="grid gap-6 lg:grid-cols-[340px_1fr] lg:items-start">
        {/* Launch Card */}
        <section className="paper-card p-5 space-y-4">
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-center gap-2">
              <Puzzle size={17} strokeWidth={1.75} style={{ color: "var(--thread)" }} />
              <h2 className="font-display text-base font-bold">Ripubblica in locale</h2>
            </div>
            <span
              className="rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide"
              style={{ background: "var(--ok-soft)", color: "var(--ok)" }}
            >
              PC
            </span>
          </div>

          {extUpToDate ? (
            <div
              className="flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-bold"
              style={{ background: "var(--ok-soft)", color: "var(--ok)" }}
            >
              <CheckCircle2 size={14} strokeWidth={2} />
              Estensione pronta (v{extVersion})
            </div>
          ) : (
            <div className="space-y-2.5">
              {extVersion && (
                <div
                  className="flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-bold"
                  style={{ background: "var(--warn-soft)", color: "var(--warn)" }}
                >
                  <AlertCircle size={14} strokeWidth={2} />
                  Rilevata v{extVersion}: serve almeno v{MIN_EXTENSION_VERSION}
                </div>
              )}
              <a
                href={`${import.meta.env.BASE_URL}vinted-extension.zip`}
                download="vinted-guardaroba-extension.zip"
                className="btn btn-primary btn-sm w-full"
              >
                <Download size={14} strokeWidth={1.75} />
                {extVersion
                  ? `Aggiorna estensione (.zip · v${MIN_EXTENSION_VERSION})`
                  : `Scarica estensione Chrome (.zip · v${MIN_EXTENSION_VERSION})`}
              </a>
            </div>
          )}

          <div className="space-y-1.5">
            <label className="field-label" htmlFor="repub-profile-url">
              URL del tuo profilo Vinted
            </label>
            <input
              id="repub-profile-url"
              type="url"
              className="field-input font-mono text-xs"
              placeholder="https://www.vinted.it/member/123456-tuonome"
              value={profileUrl}
              onChange={(e) => handleProfileChange(e.target.value)}
            />
            <p className="text-[11px]" style={{ color: "var(--muted)" }}>
              Si aggiorna automaticamente la prima volta che apri il tuo profilo con l&apos;estensione attiva.
            </p>
          </div>

          <a
            href={launchUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="btn btn-primary w-full"
          >
            <RotateCw size={15} strokeWidth={1.75} />
            {validProfile ? "Apri guardaroba Vinted (Ripubblica)" : "Apri Vinted per rilevare profilo"}
            <ExternalLink size={13} strokeWidth={1.75} />
          </a>
        </section>

        {/* Visual 3-step guide */}
        <section className="paper-card p-5 space-y-5">
          <div>
            <h2 className="font-display text-lg font-bold">Come funziona la ripubblicazione assistita</h2>
            <p className="mt-1 text-sm" style={{ color: "var(--muted)" }}>
              L&apos;estensione legge e ricompila tutto nel tuo browser senza mai cliccare <strong>Carica</strong> o <strong>Elimina</strong> al posto tuo.
            </p>
          </div>

          <ol className="space-y-3">
            <li
              className="flex gap-3 rounded-lg border p-3.5"
              style={{ borderColor: "var(--line)", background: "var(--surface)" }}
            >
              <span
                className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold"
                style={{ background: "var(--thread-soft)", color: "var(--thread)" }}
              >
                1
              </span>
              <div>
                <div className="text-sm font-bold">Apri un singolo annuncio o la coda dal guardaroba</div>
                <p className="mt-0.5 text-xs" style={{ color: "var(--muted)" }}>
                  Su ogni tuo annuncio trovi la pillola <strong>Ripubblica questo annuncio</strong>. Sul tuo profilo <code>/member/...</code> trovi la scheda <strong>Ripubblica</strong> con checkbox (venduti e riservati sono già esclusi).
                </p>
              </div>
            </li>

            <li
              className="flex gap-3 rounded-lg border p-3.5"
              style={{ borderColor: "var(--line)", background: "var(--surface)" }}
            >
              <span
                className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold"
                style={{ background: "var(--thread-soft)", color: "var(--thread)" }}
              >
                2
              </span>
              <div>
                <div className="text-sm font-bold">Verifica il nuovo modulo e premi Carica</div>
                <p className="mt-0.5 text-xs" style={{ color: "var(--muted)" }}>
                  L&apos;estensione copia foto, titolo, descrizione, prezzo, categoria, marca, taglia, condizioni e colori su <code>/items/new</code>. Controlli e clicchi <strong>Carica</strong> tu stesso.
                </p>
              </div>
            </li>

            <li
              className="flex gap-3 rounded-lg border p-3.5"
              style={{ borderColor: "var(--line)", background: "var(--surface)" }}
            >
              <span
                className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold"
                style={{ background: "var(--thread-soft)", color: "var(--thread)" }}
              >
                3
              </span>
              <div>
                <div className="text-sm font-bold">Elimina il vecchio solo dopo la creazione</div>
                <p className="mt-0.5 text-xs" style={{ color: "var(--muted)" }}>
                  Appena il nuovo annuncio è online, compare il pulsante per aprire il vecchio annuncio, eliminarlo manualmente in sicurezza e passare subito al prossimo in coda.
                </p>
              </div>
            </li>
          </ol>

          <p
            className="border-t pt-3 text-xs"
            style={{ borderColor: "var(--line)", color: "var(--muted)" }}
          >
            Nota: per usi da riga di comando su un PC con connessione domestica, il comando locale <code>vinted republish</code> resta comunque disponibile invariato.
          </p>
        </section>
      </div>
    </div>
  );
}
