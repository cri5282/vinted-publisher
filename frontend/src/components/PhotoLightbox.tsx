import { useEffect, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {
  ChevronLeft,
  ChevronRight,
  Download,
  Loader2,
  RotateCw,
  ScanSearch,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { buildGoogleLensUrl, downloadMediaFile, resolveMediaUrl } from "../api";
import type { ServerConfig } from "../types";

export interface LightboxPhoto {
  url: string;
  thumb_url?: string;
  lens_url?: string;
  filename: string;
  caption?: string;
}

interface PhotoLightboxProps {
  config: ServerConfig;
  photos: LightboxPhoto[];
  index: number | null;
  onIndexChange: (index: number | null) => void;
  onNotify?: (msg: string, tone?: "ok" | "err") => void;
  onVisualSearch?: (photo: LightboxPhoto) => void;
}

const MIN_SCALE = 1;
const MAX_SCALE = 4;

export function PhotoLightbox({
  config,
  photos,
  index,
  onIndexChange,
  onNotify,
  onVisualSearch,
}: PhotoLightboxProps) {
  const open = index !== null && index >= 0 && index < photos.length;
  const current = open ? photos[index] : null;

  const [scale, setScale] = useState(1);
  const [rotation, setRotation] = useState(0);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [loadingImg, setLoadingImg] = useState(false);
  const [downloading, setDownloading] = useState(false);

  const dragRef = useRef<{
    active: boolean;
    moved: boolean;
    pointerId: number;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
  }>({
    active: false,
    moved: false,
    pointerId: -1,
    startX: 0,
    startY: 0,
    originX: 0,
    originY: 0,
  });

  // Reset transform when changing photo or opening/closing
  useEffect(() => {
    setScale(1);
    setRotation(0);
    setOffset({ x: 0, y: 0 });
    if (open) {
      setLoadingImg(true);
    }
  }, [index, open]);

  // Keyboard shortcuts
  useEffect(() => {
    if (!open || index === null) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "ArrowLeft" && photos.length > 1) {
        e.preventDefault();
        onIndexChange((index! - 1 + photos.length) % photos.length);
      } else if (e.key === "ArrowRight" && photos.length > 1) {
        e.preventDefault();
        onIndexChange((index! + 1) % photos.length);
      } else if (e.key === "+" || e.key === "=") {
        e.preventDefault();
        setScale((s) => Math.min(MAX_SCALE, Number((s + 0.5).toFixed(2))));
      } else if (e.key === "-") {
        e.preventDefault();
        setScale((s) => {
          const next = Math.max(MIN_SCALE, Number((s - 0.5).toFixed(2)));
          if (next <= 1) setOffset({ x: 0, y: 0 });
          return next;
        });
      } else if (e.key === "0") {
        e.preventDefault();
        setScale(1);
        setRotation(0);
        setOffset({ x: 0, y: 0 });
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, index, photos.length, onIndexChange]);

  function zoomBy(delta: number) {
    setScale((prev) => {
      const next = Math.max(MIN_SCALE, Math.min(MAX_SCALE, Number((prev + delta).toFixed(2))));
      if (next <= 1) setOffset({ x: 0, y: 0 });
      return next;
    });
  }

  function resetView() {
    setScale(1);
    setRotation(0);
    setOffset({ x: 0, y: 0 });
  }

  async function handleDownload() {
    if (!current || downloading) return;
    setDownloading(true);
    try {
      await downloadMediaFile(config, current.url, current.filename);
      onNotify?.(`Download avviato: ${current.filename}`);
    } catch (e) {
      onNotify?.(e instanceof Error ? e.message : "Impossibile scaricare la foto.", "err");
    } finally {
      setDownloading(false);
    }
  }

  function handlePointerDown(e: React.PointerEvent<HTMLDivElement>) {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    dragRef.current = {
      active: true,
      moved: false,
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      originX: offset.x,
      originY: offset.y,
    };
    e.currentTarget.setPointerCapture(e.pointerId);
  }

  function handlePointerMove(e: React.PointerEvent<HTMLDivElement>) {
    const d = dragRef.current;
    if (!d.active || d.pointerId !== e.pointerId) return;
    const dx = e.clientX - d.startX;
    const dy = e.clientY - d.startY;
    if (Math.hypot(dx, dy) > 6) {
      d.moved = true;
    }
    if (scale > 1) {
      setOffset({ x: d.originX + dx, y: d.originY + dy });
    }
  }

  function handlePointerUp(e: React.PointerEvent<HTMLDivElement>) {
    const d = dragRef.current;
    if (!d.active || d.pointerId !== e.pointerId) return;
    d.active = false;
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // ignore if already released
    }
    if (!d.moved) {
      // Clean click toggles 1x <-> 2.25x zoom
      if (scale > 1.05) {
        setScale(1);
        setOffset({ x: 0, y: 0 });
      } else {
        setScale(2.25);
        setOffset({ x: 0, y: 0 });
      }
    }
  }

  function handleWheel(e: React.WheelEvent<HTMLDivElement>) {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.35 : -0.35;
    zoomBy(delta);
  }

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) onIndexChange(null);
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay
          className="fixed inset-0 z-[80] backdrop-blur-[2px]"
          style={{ background: "rgba(12, 16, 20, 0.92)" }}
        />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed inset-0 z-[80] flex flex-col text-[#F4F6F3] outline-none"
          onPointerDownOutside={(e) => e.preventDefault()}
        >
          <Dialog.Title className="sr-only">
            {current ? `Anteprima foto ${current.filename}` : "Anteprima foto"}
          </Dialog.Title>

          {/* Top Toolbar */}
          <div
            className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 sm:px-5"
            style={{
              background: "rgba(18, 24, 29, 0.85)",
              borderBottom: "1px solid rgba(255,255,255,0.1)",
            }}
          >
            <div className="flex min-w-0 items-center gap-2.5">
              {photos.length > 1 && index !== null && (
                <span
                  className="tabular-nums shrink-0 rounded-full px-2.5 py-0.5 text-xs font-bold"
                  style={{ background: "rgba(255,255,255,0.12)" }}
                >
                  {index + 1} / {photos.length}
                </span>
              )}
              <span className="truncate font-mono text-xs opacity-85 sm:text-sm">
                {current?.caption || current?.filename}
              </span>
            </div>

            <div className="flex items-center gap-1 sm:gap-1.5">
              <button
                type="button"
                onClick={() => zoomBy(-0.5)}
                disabled={scale <= MIN_SCALE}
                aria-label="Riduci zoom"
                title="Riduci zoom (-)"
                className="flex h-8 w-8 items-center justify-center rounded-lg transition-colors hover:bg-white/15 disabled:opacity-35"
              >
                <ZoomOut size={16} strokeWidth={1.75} />
              </button>
              <button
                type="button"
                onClick={resetView}
                title="Ripristina zoom (0)"
                className="tabular-nums rounded-lg px-2 py-1 text-xs font-bold transition-colors hover:bg-white/15"
              >
                {Math.round(scale * 100)}%
              </button>
              <button
                type="button"
                onClick={() => zoomBy(0.5)}
                disabled={scale >= MAX_SCALE}
                aria-label="Ingrandisci"
                title="Ingrandisci (+)"
                className="flex h-8 w-8 items-center justify-center rounded-lg transition-colors hover:bg-white/15 disabled:opacity-35"
              >
                <ZoomIn size={16} strokeWidth={1.75} />
              </button>
              <button
                type="button"
                onClick={() => setRotation((r) => (r + 90) % 360)}
                aria-label="Ruota 90 gradi"
                title="Ruota 90°"
                className="flex h-8 w-8 items-center justify-center rounded-lg transition-colors hover:bg-white/15"
              >
                <RotateCw size={15} strokeWidth={1.75} />
              </button>

              <span className="mx-1 h-4 w-px bg-white/15" aria-hidden="true" />

              {current && onVisualSearch ? (
                <button
                  type="button"
                  onClick={() => {
                    const target = current;
                    onIndexChange(null);
                    onVisualSearch(target);
                  }}
                  title="Cerca questa foto online (0 token)"
                  className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-white/15 px-2.5 text-xs font-bold text-white transition-colors hover:bg-white/25"
                >
                  <ScanSearch size={14} strokeWidth={1.9} />
                  <span className="hidden sm:inline">Cerca foto</span>
                </button>
              ) : current && !current.filename.startsWith("bozza-") ? (
                <a
                  href={buildGoogleLensUrl(config, current)}
                  target="_blank"
                  rel="noopener noreferrer"
                  title="Cerca questa foto su Google Lens (0 token)"
                  className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-white/15 px-2.5 text-xs font-bold text-white transition-colors hover:bg-white/25"
                >
                  <ScanSearch size={14} strokeWidth={1.9} />
                  <span className="hidden sm:inline">Lens</span>
                </a>
              ) : null}

              <button
                type="button"
                onClick={handleDownload}
                disabled={downloading}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-bold transition-colors hover:opacity-90 disabled:opacity-50"
                style={{ background: "var(--thread)", color: "#F6F8F5" }}
              >
                {downloading ? (
                  <Loader2 size={14} className="animate-spin" />
                ) : (
                  <Download size={14} strokeWidth={1.9} />
                )}
                <span className="hidden sm:inline">Scarica</span>
              </button>

              <Dialog.Close asChild>
                <button
                  type="button"
                  aria-label="Chiudi anteprima"
                  title="Chiudi (Esc)"
                  className="ml-1 flex h-8 w-8 items-center justify-center rounded-lg transition-colors hover:bg-white/15"
                >
                  <X size={18} strokeWidth={1.9} />
                </button>
              </Dialog.Close>
            </div>
          </div>

          {/* Interactive Image Stage */}
          <div className="relative flex flex-1 items-center justify-center overflow-hidden select-none">
            {photos.length > 1 && index !== null && (
              <>
                <button
                  type="button"
                  aria-label="Foto precedente"
                  onClick={() => onIndexChange((index - 1 + photos.length) % photos.length)}
                  className="absolute left-2.5 top-1/2 z-10 flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-full bg-black/55 text-white transition-colors hover:bg-black/80 sm:left-4"
                >
                  <ChevronLeft size={22} strokeWidth={2} />
                </button>
                <button
                  type="button"
                  aria-label="Foto successiva"
                  onClick={() => onIndexChange((index + 1) % photos.length)}
                  className="absolute right-2.5 top-1/2 z-10 flex h-10 w-10 -translate-y-1/2 items-center justify-center rounded-full bg-black/55 text-white transition-colors hover:bg-black/80 sm:right-4"
                >
                  <ChevronRight size={22} strokeWidth={2} />
                </button>
              </>
            )}

            {current && (
              <div
                className="flex h-full w-full items-center justify-center touch-none"
                style={{ cursor: scale > 1 ? "grab" : "zoom-in" }}
                onPointerDown={handlePointerDown}
                onPointerMove={handlePointerMove}
                onPointerUp={handlePointerUp}
                onWheel={handleWheel}
              >
                {loadingImg && (
                  <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
                    <Loader2 size={28} className="animate-spin text-white/70" />
                  </div>
                )}
                <img
                  key={current.url}
                  src={resolveMediaUrl(config, current.url)}
                  alt={current.filename}
                  draggable={false}
                  onLoad={() => setLoadingImg(false)}
                  onError={() => setLoadingImg(false)}
                  className="max-h-[82vh] max-w-[92vw] rounded object-contain shadow-2xl transition-transform duration-150 ease-out"
                  style={{
                    transform: `translate3d(${offset.x}px, ${offset.y}px, 0) scale(${scale}) rotate(${rotation}deg)`,
                  }}
                />
              </div>
            )}

            <p className="pointer-events-none absolute bottom-2 left-1/2 hidden -translate-x-1/2 rounded-full bg-black/55 px-3 py-1 text-[11px] text-white/75 sm:block">
              Clicca o usa la rotellina per ingrandire · trascina per spostarti
            </p>
          </div>

          {/* Bottom Filmstrip for multi-photo galleries */}
          {photos.length > 1 && index !== null && (
            <div
              className="no-scrollbar flex items-center justify-center gap-2 overflow-x-auto px-3 py-2.5"
              style={{
                background: "rgba(18, 24, 29, 0.85)",
                borderTop: "1px solid rgba(255,255,255,0.1)",
              }}
            >
              {photos.map((p, i) => {
                const active = i === index;
                return (
                  <button
                    key={`${p.filename}-${i}`}
                    type="button"
                    onClick={() => onIndexChange(i)}
                    className="h-12 w-12 shrink-0 overflow-hidden rounded-md border-2 transition-all"
                    style={{
                      borderColor: active ? "var(--thread)" : "rgba(255,255,255,0.18)",
                      opacity: active ? 1 : 0.6,
                    }}
                  >
                    <img
                      src={resolveMediaUrl(config, p.thumb_url || p.url)}
                      alt={p.filename}
                      className="h-full w-full object-cover"
                    />
                  </button>
                );
              })}
            </div>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
