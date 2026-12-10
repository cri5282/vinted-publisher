import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { CheckCircle2, KeyRound, Link2, Loader2, ShieldAlert, X } from "lucide-react";
import { api, ApiError, saveServerConfig } from "../api";
import type { ServerConfig } from "../types";

interface ConnectionDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  config: ServerConfig;
  onSave: (cfg: ServerConfig) => void;
}

export function ConnectionDialog({ open, onOpenChange, config, onSave }: ConnectionDialogProps) {
  const [baseUrl, setBaseUrl] = useState(config.baseUrl);
  const [token, setToken] = useState(config.token);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (open) {
      setBaseUrl(config.baseUrl);
      setToken(config.token);
      setTestResult(null);
    }
  }, [open, config]);

  async function handleTest() {
    setTesting(true);
    setTestResult(null);
    const candidate: ServerConfig = {
      baseUrl: baseUrl.trim().replace(/\/+$/, ""),
      token: token.trim(),
    };
    try {
      const h = await api.health(candidate);
      await api.overview(candidate);
      setTestResult({
        ok: true,
        text: `Connesso al server Oracle (${h.domain}, v${h.version}).`,
      });
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "Errore durante il test.";
      setTestResult({ ok: false, text: msg });
    } finally {
      setTesting(false);
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const saved = saveServerConfig({ baseUrl, token });
    onSave(saved);
    onOpenChange(false);
  }

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/45" />
        <Dialog.Content
          className="fixed left-1/2 top-1/2 z-50 w-[min(92vw,480px)] -translate-x-1/2 -translate-y-1/2 paper-card p-6 shadow-xl"
          style={{ background: "var(--tag)" }}
        >
          <div className="flex items-start justify-between gap-4">
            <div>
              <Dialog.Title className="font-display text-2xl font-extrabold">
                Connessione server Oracle
              </Dialog.Title>
              <Dialog.Description className="mt-1 text-sm" style={{ color: "var(--muted)" }}>
                Indirizzo HTTPS Tailscale e token personale restano salvati solo su questo dispositivo.
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <button
                type="button"
                aria-label="Chiudi"
                className="rounded-full p-1.5 hover:opacity-75"
                style={{ color: "var(--muted)" }}
              >
                <X size={20} strokeWidth={1.5} />
              </button>
            </Dialog.Close>
          </div>

          <form onSubmit={handleSubmit} className="mt-5 space-y-4">
            <div>
              <label className="field-label" htmlFor="oracle-url">
                <span className="inline-flex items-center gap-1.5">
                  <Link2 size={13} strokeWidth={1.75} />
                  URL HTTPS del server Oracle
                </span>
              </label>
              <input
                id="oracle-url"
                type="url"
                className="field-input"
                placeholder="https://oracle-vm.tailxxxx.ts.net"
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
              />
              <p className="mt-1.5 text-xs" style={{ color: "var(--muted)" }}>
                Lascia vuoto se stai aprendo la pagina direttamente da <code>vinted web</code> in locale.
              </p>
            </div>

            <div>
              <label className="field-label" htmlFor="oracle-token">
                <span className="inline-flex items-center gap-1.5">
                  <KeyRound size={13} strokeWidth={1.75} />
                  Token API (WEB_API_TOKEN)
                </span>
              </label>
              <input
                id="oracle-token"
                type="password"
                className="field-input"
                placeholder="Incolla il token dal .env del server"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                autoComplete="off"
              />
            </div>

            {testResult && (
              <div
                className="flex items-start gap-2.5 rounded-lg px-3.5 py-2.5 text-sm"
                style={{
                  background: testResult.ok ? "var(--ok-soft)" : "var(--err-soft)",
                  color: testResult.ok ? "var(--ok)" : "var(--err)",
                }}
              >
                {testResult.ok ? (
                  <CheckCircle2 size={18} strokeWidth={1.6} className="mt-0.5 shrink-0" />
                ) : (
                  <ShieldAlert size={18} strokeWidth={1.6} className="mt-0.5 shrink-0" />
                )}
                <span>{testResult.text}</span>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={handleTest}
                disabled={testing}
              >
                {testing && <Loader2 size={15} className="animate-spin" />}
                Verifica connessione
              </button>
              <div className="flex items-center gap-2">
                <Dialog.Close asChild>
                  <button type="button" className="btn btn-subtle btn-sm">
                    Annulla
                  </button>
                </Dialog.Close>
                <button type="submit" className="btn btn-primary btn-sm">
                  Salva e collega
                </button>
              </div>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
