import { useEffect, useState } from "react";
import * as Tabs from "@radix-ui/react-tabs";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  ExternalLink,
  ListChecks,
  Loader2,
  Plus,
  Puzzle,
  RotateCcw,
  Save,
  Trash2,
} from "lucide-react";
import type { ProductTypeTemplate, StyleResponse, TemplatesConfig } from "../types";
import {
  formatRelativeDate,
  getInstalledExtensionVersion,
  isExtensionUpToDate,
  loadVintedProfileUrl,
  MIN_EXTENSION_VERSION,
  saveVintedProfileUrl,
  VINTED_CONDITIONS,
} from "../utils";

interface StileViewProps {
  styleData: StyleResponse | null;
  templates: TemplatesConfig | null;
  onSaveTemplates: (tpl: TemplatesConfig) => Promise<void>;
  onResetTemplates: () => Promise<void>;
  onOpenStandardize: () => void;
}

const TONES: { id: TemplatesConfig["tone"]; label: string; hint: string }[] = [
  { id: "diretto", label: "Diretto", hint: "Sintetico, naturale e senza fronzoli" },
  { id: "dettagliato", label: "Dettagliato", hint: "Ordinato con specifiche tecniche puntuali" },
  { id: "cordiale", label: "Cordiale", hint: "Caloroso e rassicurante" },
];

function cleanBaseUrl(raw: string): string {
  return raw.trim().replace(/#.*$/, "");
}

function isVintedProfileUrl(raw: string): boolean {
  const clean = cleanBaseUrl(raw);
  return /^https:\/\/(?:www\.)?vinted\.[a-z.]+\/member\/[^/?#]+/i.test(clean);
}

export function StileView({
  styleData,
  templates,
  onSaveTemplates,
  onResetTemplates,
  onOpenStandardize,
}: StileViewProps) {
  const [draft, setDraft] = useState<TemplatesConfig | null>(templates);
  const [saving, setSaving] = useState(false);
  const [extVersion, setExtVersion] = useState<string>(() => getInstalledExtensionVersion());
  const [profileUrl, setProfileUrl] = useState<string>(() => loadVintedProfileUrl());

  const extUpToDate = isExtensionUpToDate(extVersion);
  const validProfile = isVintedProfileUrl(profileUrl);
  const styleLaunchUrl = validProfile
    ? `${cleanBaseUrl(profileUrl)}#vp_action=style`
    : "https://www.vinted.it";

  useEffect(() => {
    if (templates) setDraft(templates);
  }, [templates]);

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

  const listings = styleData?.listings || [];

  function handleProfileChange(val: string) {
    setProfileUrl(val);
    saveVintedProfileUrl(val);
  }

  async function handleSave() {
    if (!draft) return;
    setSaving(true);
    try {
      await onSaveTemplates(draft);
    } finally {
      setSaving(false);
    }
  }

  async function handleReset() {
    setSaving(true);
    try {
      await onResetTemplates();
    } finally {
      setSaving(false);
    }
  }

  function updateProductType(idx: number, patch: Partial<ProductTypeTemplate>) {
    setDraft((prev) => {
      if (!prev) return prev;
      const copy = [...prev.product_types];
      copy[idx] = { ...copy[idx], ...patch };
      return { ...prev, product_types: copy };
    });
  }

  function addProductType() {
    setDraft((prev) => {
      if (!prev) return prev;
      const id = `tipo-${prev.product_types.length + 1}`;
      return {
        ...prev,
        product_types: [
          ...prev.product_types,
          { id, label: "Nuovo tipo", keywords: "", pattern: "" },
        ],
      };
    });
  }

  function removeProductType(idx: number) {
    setDraft((prev) => {
      if (!prev) return prev;
      return {
        ...prev,
        product_types: prev.product_types.filter((_, i) => i !== idx),
      };
    });
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="font-display text-3xl font-extrabold leading-tight sm:text-4xl">
          Pattern &amp; Stile AI
        </h1>
        <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--muted)" }}>
          Definisci il pattern base di scrittura per stato e tipo di prodotto, abbinato alle tue inserzioni reali su Vinted.
        </p>
      </header>

      <Tabs.Root defaultValue="pattern" className="space-y-6">
        <Tabs.List
          className="inline-flex rounded-full p-1"
          style={{ background: "var(--surface)", border: "1px solid var(--line)" }}
        >
          <Tabs.Trigger
            value="pattern"
            className="rounded-full px-4 py-1.5 text-sm font-bold transition-colors data-[state=active]:bg-[var(--ink)] data-[state=active]:text-[var(--paper)]"
          >
            Pattern &amp; Regole
          </Tabs.Trigger>
          <Tabs.Trigger
            value="vinted"
            className="rounded-full px-4 py-1.5 text-sm font-bold transition-colors data-[state=active]:bg-[var(--ink)] data-[state=active]:text-[var(--paper)]"
          >
            Stile Vinted ({listings.length})
          </Tabs.Trigger>
        </Tabs.List>

        {/* TAB 1: Configurable Pattern & Condition/Category Rules */}
        <Tabs.Content value="pattern" className="space-y-6">
          {!draft ? (
            <div className="paper-panel p-8 text-center text-sm" style={{ color: "var(--muted)" }}>
              Caricamento pattern...
            </div>
          ) : (
            <>
              {/* Base Pattern + Tone + Footer */}
              <section className="paper-card p-5 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="font-display text-lg font-bold">Struttura base della descrizione</h2>
                    <p className="text-xs" style={{ color: "var(--muted)" }}>
                      Gemini applica questo schema a ogni nuovo prodotto arrivato da Syncthing o caricato a mano.
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      className="btn btn-subtle btn-sm"
                      disabled={saving}
                      onClick={handleReset}
                    >
                      <RotateCcw size={14} strokeWidth={1.75} />
                      Predefiniti
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={saving}
                      onClick={handleSave}
                    >
                      {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} strokeWidth={1.75} />}
                      Salva pattern
                    </button>
                  </div>
                </div>

                <div
                  className="rounded-lg border p-4 space-y-3"
                  style={{ borderColor: "var(--line)", background: "var(--surface)" }}
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <h3 className="font-display text-sm font-bold">Formato titolo (profilo lineare)</h3>
                      <p className="text-xs" style={{ color: "var(--muted)" }}>
                        Ogni nuovo annuncio e importazione segue questo schema uniforme (senza taglia, condizioni o fronzoli nel titolo).
                      </p>
                    </div>
                    <button
                      type="button"
                      className="btn btn-subtle btn-sm"
                      disabled={saving}
                      onClick={async () => {
                        if (draft && templates && JSON.stringify(draft) !== JSON.stringify(templates)) {
                          await handleSave();
                        }
                        onOpenStandardize();
                      }}
                    >
                      <ListChecks size={14} strokeWidth={1.75} />
                      Omologa articoli in Armadio
                    </button>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div>
                      <label className="field-label" htmlFor="tpl-title-pattern">
                        Schema titolo
                      </label>
                      <input
                        id="tpl-title-pattern"
                        type="text"
                        className="field-input text-sm"
                        value={draft.title_pattern ?? "Marca - Tipo Prodotto"}
                        onChange={(e) => setDraft({ ...draft, title_pattern: e.target.value })}
                        placeholder="Marca - Tipo Prodotto"
                      />
                    </div>
                    <div>
                      <label className="field-label" htmlFor="tpl-title-example">
                        Esempio di riferimento
                      </label>
                      <input
                        id="tpl-title-example"
                        type="text"
                        className="field-input text-sm"
                        value={draft.title_example ?? "Conte Of Florence - Polo Bianca"}
                        onChange={(e) => setDraft({ ...draft, title_example: e.target.value })}
                        placeholder="Conte Of Florence - Polo Bianca"
                      />
                    </div>
                  </div>
                </div>

                <div>
                  <span className="field-label">Tono di scrittura</span>
                  <div className="grid gap-2.5 sm:grid-cols-3">
                    {TONES.map((t) => {
                      const active = draft.tone === t.id;
                      return (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => setDraft({ ...draft, tone: t.id })}
                          className="rounded-lg border p-3 text-left transition-colors"
                          style={{
                            borderColor: active ? "var(--thread)" : "var(--line)",
                            background: active ? "var(--thread-soft)" : "var(--surface)",
                          }}
                        >
                          <div className="text-sm font-bold">{t.label}</div>
                          <div className="mt-0.5 text-xs" style={{ color: "var(--muted)" }}>
                            {t.hint}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div>
                  <label className="field-label" htmlFor="tpl-base">
                    Pattern base (ordine dei paragrafi)
                  </label>
                  <textarea
                    id="tpl-base"
                    rows={5}
                    className="field-input resize-y text-sm"
                    value={draft.base_pattern}
                    onChange={(e) => setDraft({ ...draft, base_pattern: e.target.value })}
                  />
                </div>

                <div className="grid gap-4 sm:grid-cols-[1fr_auto] sm:items-end">
                  <div>
                    <label className="field-label" htmlFor="tpl-footer">
                      Nota di chiusura fissa (in fondo a ogni annuncio)
                    </label>
                    <input
                      id="tpl-footer"
                      type="text"
                      className="field-input text-sm"
                      value={draft.footer}
                      onChange={(e) => setDraft({ ...draft, footer: e.target.value })}
                      placeholder="es. Spedizione rapida e imballaggio accurato."
                    />
                  </div>
                  <label className="flex cursor-pointer items-center gap-2 pb-2 text-sm font-bold">
                    <input
                      type="checkbox"
                      checked={draft.use_emoji}
                      onChange={(e) => setDraft({ ...draft, use_emoji: e.target.checked })}
                      style={{ accentColor: "var(--thread)" }}
                    />
                    Consenti emoji sobrie
                  </label>
                </div>
              </section>

              {/* Condition Rules */}
              <section className="paper-card p-5 space-y-4">
                <div>
                  <h2 className="font-display text-lg font-bold">Regole per stato del prodotto</h2>
                  <p className="text-xs" style={{ color: "var(--muted)" }}>
                    Come adattare descrizione e prezzo suggerito (anche rispetto al listino trovato col codice a barre) in base alle condizioni reali.
                  </p>
                </div>
                <div className="space-y-3">
                  {VINTED_CONDITIONS.map((cond) => (
                    <div key={cond}>
                      <label className="field-label" htmlFor={`cond-${cond}`}>
                        {cond}
                      </label>
                      <textarea
                        id={`cond-${cond}`}
                        rows={2}
                        className="field-input resize-y text-sm"
                        value={draft.condition_rules[cond] || ""}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            condition_rules: { ...draft.condition_rules, [cond]: e.target.value },
                          })
                        }
                      />
                    </div>
                  ))}
                </div>
              </section>

              {/* Product Type Patterns */}
              <section className="paper-card p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="font-display text-lg font-bold">Pattern per tipo di prodotto</h2>
                    <p className="text-xs" style={{ color: "var(--muted)" }}>
                      Gemini riconosce automaticamente la categoria (dalle foto e dal codice a barre) e applica le istruzioni dedicate.
                    </p>
                  </div>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={addProductType}>
                    <Plus size={14} strokeWidth={1.75} />
                    Aggiungi tipo
                  </button>
                </div>

                <div className="space-y-3">
                  {draft.product_types.map((pt, idx) => (
                    <details
                      key={`${pt.id}-${idx}`}
                      open={idx < 2}
                      className="rounded-lg border p-3.5"
                      style={{ borderColor: "var(--line)", background: "var(--surface)" }}
                    >
                      <summary className="flex cursor-pointer list-none items-center justify-between gap-3">
                        <div>
                          <span className="font-display text-sm font-bold">{pt.label}</span>
                          <span className="ml-2 font-mono text-xs" style={{ color: "var(--muted)" }}>
                            {pt.id}
                          </span>
                        </div>
                        {draft.product_types.length > 1 && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.preventDefault();
                              removeProductType(idx);
                            }}
                            aria-label={`Elimina ${pt.label}`}
                            className="rounded p-1"
                            style={{ color: "var(--err)" }}
                          >
                            <Trash2 size={14} strokeWidth={1.75} />
                          </button>
                        )}
                      </summary>

                      <div className="mt-3 space-y-3 border-t pt-3" style={{ borderColor: "var(--line)" }}>
                        <div className="grid gap-3 sm:grid-cols-2">
                          <div>
                            <label className="field-label">Nome categoria</label>
                            <input
                              type="text"
                              className="field-input py-1.5 text-sm"
                              value={pt.label}
                              onChange={(e) => updateProductType(idx, { label: e.target.value })}
                            />
                          </div>
                          <div>
                            <label className="field-label">Parole chiave di riconoscimento</label>
                            <input
                              type="text"
                              className="field-input py-1.5 text-sm"
                              value={pt.keywords}
                              onChange={(e) => updateProductType(idx, { keywords: e.target.value })}
                            />
                          </div>
                        </div>
                        <div>
                          <label className="field-label">Istruzioni specifiche</label>
                          <textarea
                            rows={2}
                            className="field-input resize-y text-sm"
                            value={pt.pattern}
                            onChange={(e) => updateProductType(idx, { pattern: e.target.value })}
                          />
                        </div>
                      </div>
                    </details>
                  ))}
                </div>

                <div className="flex justify-end pt-1">
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={saving}
                    onClick={handleSave}
                  >
                    {saving ? <Loader2 size={15} className="animate-spin" /> : <Save size={15} strokeWidth={1.75} />}
                    Salva tutte le regole
                  </button>
                </div>
              </section>
            </>
          )}
        </Tabs.Content>

        {/* TAB 2: Existing Vinted Style Cache */}
        <Tabs.Content value="vinted" className="space-y-5">
          <section className="paper-card p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <Puzzle size={17} strokeWidth={1.75} style={{ color: "var(--thread)" }} />
                  <h2 className="font-display text-base font-bold">Sincronizza dal tuo browser PC</h2>
                </div>
                <p className="mt-1 text-xs" style={{ color: "var(--muted)" }}>
                  L&apos;estensione legge gli annunci attivi dal tuo profilo Vinted nel browser locale e li invia a Oracle come riferimento aggiuntivo di tono e fascia prezzi.
                </p>
              </div>
              {extUpToDate ? (
                <span
                  className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-bold"
                  style={{ background: "var(--ok-soft)", color: "var(--ok)" }}
                >
                  <CheckCircle2 size={13} strokeWidth={2} />
                  Estensione v{extVersion}
                </span>
              ) : (
                <a
                  href={`${import.meta.env.BASE_URL}vinted-extension.zip`}
                  download="vinted-guardaroba-extension.zip"
                  className="btn btn-primary btn-sm shrink-0"
                >
                  <Download size={14} strokeWidth={1.75} />
                  {extVersion ? `Aggiorna (v${MIN_EXTENSION_VERSION})` : `Scarica estensione`}
                </a>
              )}
            </div>

            {extVersion && !extUpToDate && (
              <div
                className="flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-bold"
                style={{ background: "var(--warn-soft)", color: "var(--warn)" }}
              >
                <AlertCircle size={14} strokeWidth={2} />
                Rilevata v{extVersion}: aggiorna alla v{MIN_EXTENSION_VERSION} per sincronizzare lo stile in locale.
              </div>
            )}

            <div className="grid gap-3 sm:grid-cols-[1fr_auto] sm:items-end">
              <div>
                <label className="field-label" htmlFor="style-profile-url">
                  URL del tuo profilo Vinted
                </label>
                <input
                  id="style-profile-url"
                  type="url"
                  className="field-input font-mono text-xs"
                  placeholder="https://www.vinted.it/member/123456-tuonome"
                  value={profileUrl}
                  onChange={(e) => handleProfileChange(e.target.value)}
                />
              </div>
              <a
                href={styleLaunchUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="btn btn-primary btn-sm shrink-0"
              >
                {validProfile ? "Apri profilo Vinted (Stile AI)" : "Apri Vinted"}
                <ExternalLink size={13} strokeWidth={1.75} />
              </a>
            </div>
          </section>

          <section className="paper-card flex flex-wrap items-center justify-between gap-4 p-5">
            <div>
              <span className="field-label mb-1">Inserzioni in cache</span>
              <p className="font-display text-2xl font-extrabold tabular-nums">
                {listings.length}{" "}
                <span className="text-sm font-normal" style={{ color: "var(--muted)" }}>
                  / max {styleData?.sample_size ?? 15}
                </span>
              </p>
            </div>
            <div className="text-left sm:text-right">
              <span className="field-label mb-1">Ultimo aggiornamento</span>
              <p className="text-sm font-bold tabular-nums">
                {formatRelativeDate(styleData?.fetched_at)}
              </p>
            </div>
          </section>

          {listings.length === 0 ? (
            <div className="paper-panel p-8 text-center">
              <p className="font-display text-base font-bold">Nessun riferimento di stile salvato</p>
              <p className="mt-1 text-sm" style={{ color: "var(--muted)" }}>
                Clicca <strong>Apri profilo Vinted (Stile AI)</strong> e poi <strong>Sincronizza stile su Oracle</strong> dal pannello dell&apos;estensione.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {listings.map((ex, idx) => (
                <details key={`${ex.title}-${idx}`} className="paper-card p-4">
                  <summary className="flex cursor-pointer list-none items-baseline justify-between gap-4">
                    <div className="min-w-0">
                      <span className="font-display text-base font-bold">
                        {ex.title || `Inserzione #${idx + 1}`}
                      </span>
                      <span className="ml-2.5 text-xs" style={{ color: "var(--muted)" }}>
                        {[ex.brand, ex.size, ex.category].filter(Boolean).join(" · ")}
                      </span>
                    </div>
                    <span className="tabular-nums shrink-0 text-sm font-bold">{ex.price || "—"}</span>
                  </summary>
                  {ex.description && (
                    <p
                      className="mt-3 whitespace-pre-wrap border-t pt-3 text-sm"
                      style={{ borderColor: "var(--line)", color: "var(--muted)" }}
                    >
                      {ex.description}
                    </p>
                  )}
                </details>
              ))}
            </div>
          )}
        </Tabs.Content>
      </Tabs.Root>
    </div>
  );
}
