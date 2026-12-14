"""CLI entry point: scan, preview, publish, login, fetch-style."""
from __future__ import annotations
import os
import sys
from pathlib import Path

import click
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.prompt import Prompt, Confirm

from .models import StateStore, Status, ListingData
from .scanner import scan_directory
from .media import (
    optimize_sync_dir_photos,
    ordered_photos,
    read_folder_hint,
    resolve_folder_photos,
)
from .ai import analyze_and_generate, default_gemini_model
from . import barcode as barcode_mod
from . import browser

console = Console()

load_dotenv()

def _sync_dir() -> Path:
    return Path(os.getenv("SYNC_DIR", "~/Sync/Vinted")).expanduser()

def _domain() -> str:
    return os.getenv("VINTED_DOMAIN", "vinted.it")

def _state() -> StateStore:
    return StateStore(Path.home() / ".vinted-publisher" / "state.json")

def _api_key() -> str:
    key = os.getenv("GEMINI_API_KEY", "")
    if not key:
        console.print("[red]GEMINI_API_KEY non configurata. Controlla .env[/red]")
        sys.exit(1)
    return key


@click.group()
def cli():
    """Vinted auto-publisher — crea inserzioni dalle foto."""
    pass


@cli.command()
def login():
    """Apri il browser per il login su Vinted."""
    browser.login(_domain())


@cli.command(name="fetch-style")
def fetch_style():
    """Scarica le tue inserzioni esistenti come riferimento di stile."""
    limit = int(os.getenv("STYLE_SAMPLE_SIZE", "15"))
    console.print(f"Scarico fino a {limit} inserzioni da {_domain()}...")
    try:
        listings = browser.fetch_listings(_domain(), limit)
    except RuntimeError as e:
        console.print(f"[red]{e}[/red]")
        return
    state = _state()
    state.set_style_cache(listings)
    console.print(f"[green]{len(listings)} inserzioni salvate come riferimento di stile.[/green]")
    for l in listings[:5]:
        console.print(f"  • {l.get('title', '?')} — {l.get('price', '?')}")
    if len(listings) > 5:
        console.print(f"  ... e altre {len(listings) - 5}")


@cli.command()
def scan():
    """Cerca nuovi prodotti nella cartella sync e analizzali con AI."""
    sync = _sync_dir()
    if not sync.exists():
        console.print(f"[red]Cartella non trovata: {sync}[/red]")
        console.print("Configura SYNC_DIR nel file .env")
        return

    from .inbox import process_inbox

    inbox_res = process_inbox(sync)
    if inbox_res["created"]:
        console.print(
            f"[cyan]Raggruppati automaticamente {len(inbox_res['created'])} articoli dalla cartella principale.[/cyan]"
        )

    state = _state()
    items = scan_directory(sync)
    new_items = [it for it in items if not state.is_processed(it.folder)]

    if not new_items:
        console.print("[yellow]Nessun nuovo prodotto trovato.[/yellow]")
        return

    console.print(f"[green]Trovati {len(new_items)} nuovi prodotti.[/green]")
    style = state.get_style_cache()
    if not style:
        console.print("[yellow]Nessun riferimento di stile. Esegui 'fetch-style' per risultati migliori.[/yellow]")

    api_key = _api_key()
    templates = state.get_templates()
    model_name = default_gemini_model()

    for item in new_items:
        console.print(f"\n📸 Analizzo [bold]{item.folder}[/bold] ({len(item.photos)} foto)...")
        try:
            barcode_info = None
            hint = read_folder_hint(sync, item.folder)
            detected = barcode_mod.classify_lookup_query(hint or item.folder, allow_generic=bool(hint))
            if detected:
                console.print(f"  🔎 Ricerca {detected[1]} [cyan]{detected[0]}[/cyan]...")
                barcode_info = barcode_mod.research_product(
                    detected[0],
                    api_key=api_key,
                    model=model_name,
                    allow_generic=True,
                )
                if barcode_info and barcode_info.get("found"):
                    console.print(f"  [green]✓[/green] Trovato: {barcode_info.get('product_name', '?')}")
            no_label = not detected
            web_sources: list[dict[str, str]] = []
            listing = analyze_and_generate(
                item.photos,
                style,
                api_key,
                model=model_name,
                barcode_report=barcode_info,
                templates=templates,
                enable_web_search=no_label,
                web_sources_out=web_sources,
            )
            if no_label:
                barcode_info = {
                    "barcode": "",
                    "query": "",
                    "kind": "NO_LABEL",
                    "found": False,
                    "has_label": False,
                    "sources": web_sources,
                    "providers_hit": ["vision_web_search"] if web_sources else ["vision_only"],
                }
            state.mark(item.folder, Status.ANALYZED, listing_data=listing, barcode_info=barcode_info)
            console.print(f"  [green]✓[/green] {listing.title} — €{listing.price:.2f}")
        except Exception as e:
            console.print(f"  [red]✗ Errore: {e}[/red]")
            state.mark(item.folder, Status.PENDING)


@cli.command()
def preview():
    """Mostra le inserzioni analizzate per approvazione."""
    state = _state()
    pending = state.pending_items()

    if not pending:
        console.print("[yellow]Nessuna inserzione in attesa. Esegui 'scan' prima.[/yellow]")
        return

    sync = _sync_dir()
    for folder, data in pending.items():
        ld = data.get("listing_data")
        if not ld:
            continue
        listing = ListingData.from_dict(ld)

        table = Table(title=f"📦 {folder}", show_header=False, border_style="blue")
        table.add_column("Campo", style="bold")
        table.add_column("Valore")
        table.add_row("Titolo", listing.title)
        table.add_row("Descrizione", listing.description[:200] + ("..." if len(listing.description) > 200 else ""))
        table.add_row("Categoria", " > ".join(listing.category_path))
        table.add_row("Brand", listing.brand or "—")
        table.add_row("Taglia", listing.size or "—")
        table.add_row("Condizione", listing.condition)
        table.add_row("Colore", listing.color or "—")
        table.add_row("Materiale", listing.material or "—")
        table.add_row("Prezzo", f"€{listing.price:.2f}")
        console.print(table)

        # Photos
        photos_dir = sync / folder
        if photos_dir.is_dir():
            photos = sorted(f.name for f in photos_dir.iterdir() if f.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
            console.print(f"  Foto: {', '.join(photos)}")

        choice = Prompt.ask(
            "  Azione",
            choices=["approva", "modifica", "salta"],
            default="approva",
        )

        if choice == "approva":
            state.mark(folder, Status.APPROVED, listing_data=listing)
            console.print("  [green]Approvato ✓[/green]")
        elif choice == "modifica":
            new_title = Prompt.ask("  Titolo", default=listing.title)
            new_desc = Prompt.ask("  Descrizione", default=listing.description)
            new_price = float(Prompt.ask("  Prezzo", default=str(listing.price)))
            new_size = Prompt.ask("  Taglia", default=listing.size)
            listing.title = new_title
            listing.description = new_desc
            listing.price = new_price
            listing.size = new_size
            state.mark(folder, Status.APPROVED, listing_data=listing)
            console.print("  [green]Modificato e approvato ✓[/green]")
        else:
            state.mark(folder, Status.SKIPPED)
            console.print("  [yellow]Saltato[/yellow]")


@cli.command()
@click.option("--auto-publish", is_flag=True, default=False, help="Pubblica subito invece di salvare come bozza")
def publish(auto_publish: bool):
    """Pubblica le inserzioni approvate su Vinted."""
    state = _state()
    draft = not auto_publish and os.getenv("DEFAULT_MODE", "draft") == "draft"
    sync = _sync_dir()
    domain = _domain()

    approved = {k: v for k, v in state.pending_items().items() if v["status"] == Status.APPROVED.value}
    if not approved:
        console.print("[yellow]Nessuna inserzione approvata. Esegui 'preview' prima.[/yellow]")
        return

    console.print(f"{'Bozza' if draft else 'Pubblicazione'} di {len(approved)} inserzioni...")

    for folder, data in approved.items():
        ld = ListingData.from_dict(data["listing_data"])
        photos = ordered_photos(resolve_folder_photos(sync, folder), ld.photo_order)
        if not photos:
            console.print(f"\n[yellow]⏭ {ld.title or folder}: nessuna foto trovata, salto.[/yellow]")
            continue

        console.print(f"\n📤 {'Bozza' if draft else 'Pubblico'}: {ld.title}")
        try:
            result = browser.create_listing(
                domain=domain,
                title=ld.title,
                description=ld.description,
                category_path=ld.category_path,
                brand=ld.brand,
                size=ld.size,
                condition=ld.condition,
                color=ld.color,
                price=ld.price,
                photos=photos,
                draft=draft,
                material=ld.material,
                gender=ld.gender,
            )
            status = Status.DRAFT if draft else Status.PUBLISHED
            state.mark(folder, status, listing_data=ld, listing_id=result)
            console.print(f"  [green]✓ {result}[/green]")
        except Exception as e:
            console.print(f"  [red]✗ Errore: {e}[/red]")

        _delay_between_listings()


def _delay_between_listings():
    import time, random
    wait = random.uniform(15, 45)
    console.print(f"  ⏳ Attendo {wait:.0f}s prima della prossima...")
    time.sleep(wait)


@cli.command()
@click.option("--headed", is_flag=True, default=False, help="Mostra il browser durante l'esecuzione")
@click.option("--dry-run", is_flag=True, default=False, help="Simula: scrape dati senza cancellare/ricreare")
@click.option("--limit", type=int, default=None, help="Processa solo i primi N annunci")
@click.option("--only", default=None, help="ID annunci separati da virgola (es. per riprovare quelli falliti)")
def republish(headed: bool, dry_run: bool, limit: int | None, only: str | None):
    """Cancella e ricrea tutti gli annunci come nuovi."""
    domain = _domain()
    console.print(f"{'[yellow]DRY RUN:[/yellow] ' if dry_run else ''}Ripubblicazione annunci su {domain}...")
    if not dry_run:
        console.print("[bold]Ogni annuncio verrà cancellato e ricreato da zero.[/bold]")
    try:
        ids = [i.strip() for i in only.split(",") if i.strip()] if only else None
        results = browser.republish(domain, headed=headed, dry_run=dry_run, limit=limit, only=ids)
    except RuntimeError as e:
        console.print(f"[red]{e}[/red]")
        return

    ok = sum(1 for r in results if r["status"] == "ok")
    err = sum(1 for r in results if r["status"].startswith("error"))
    console.print(f"\n[green]{ok} ricreati[/green], [red]{err} errori[/red] su {len(results)} totali.")
    for r in results:
        icon = "✓" if r["status"] == "ok" else "⏭" if "dry" in r["status"] or r["status"].startswith("skip") else "✗"
        title = r.get("title", "")
        url = r.get("new_url", "")
        label = f"{title} → {url}" if title and url else r["id"]
        console.print(f"  {icon} {label} — {r['status']}")


@cli.command()
@click.option("--host", default="127.0.0.1", help="Indirizzo di bind (usa 127.0.0.1 dietro tailscale serve)")
@click.option("--port", default=8765, help="Porta locale")
def web(host: str, port: int):
    """Avvia il server API e l'interfaccia web."""
    from .web import serve
    serve(port=port, host=host)


@cli.command()
def status():
    """Mostra lo stato di tutti i prodotti processati."""
    state = _state()
    if not state._data["processed"]:
        console.print("[yellow]Nessun prodotto processato.[/yellow]")
        return

    table = Table(title="Stato prodotti")
    table.add_column("Cartella")
    table.add_column("Stato")
    table.add_column("Titolo")
    table.add_column("Prezzo")
    table.add_column("ID Vinted")

    for folder, data in state._data["processed"].items():
        ld = data.get("listing_data") or {}
        table.add_row(
            folder,
            data["status"],
            ld.get("title", "—"),
            f"€{ld['price']:.2f}" if ld.get("price") else "—",
            data.get("listing_id") or "—",
        )
    console.print(table)


@cli.command()
@click.argument("folder")
def reset(folder: str):
    """Resetta lo stato di un prodotto per riprocessarlo."""
    state = _state()
    if folder in state._data["processed"]:
        del state._data["processed"][folder]
        state.save()
        console.print(f"[green]{folder} resettato.[/green]")
    else:
        console.print(f"[yellow]{folder} non trovato.[/yellow]")


@cli.command(name="optimize-photos")
@click.option("--dry-run", is_flag=True, default=False, help="Mostra solo le foto fuori limite senza modificarle")
def optimize_photos(dry_run: bool):
    """Riduce in blocco le foto in SYNC_DIR che eccedono i limiti Vinted."""
    sync = _sync_dir()
    if not sync.exists():
        console.print(f"[red]Cartella SYNC_DIR non trovata: {sync}[/red]")
        return

    res = optimize_sync_dir_photos(sync, dry_run=dry_run)
    console.print(
        f"Controllate: [bold]{res['checked']}[/bold] | "
        f"Fuori limite: [yellow]{res['oversized']}[/yellow] | "
        f"Ottimizzate: [green]{res['optimized']}[/green] | "
        f"Spazio risparmiato: [cyan]{res['saved_bytes'] / 1_000_000:.2f} MB[/cyan]"
    )
    for item in res["items"]:
        before_mb = item["before_bytes"] / 1_000_000
        after_mb = item["after_bytes"] / 1_000_000
        if dry_run:
            console.print(
                f"  • {item['path']} ({before_mb:.2f} MB, {item['width']}x{item['height']})"
            )
        else:
            dest = f" → {item['converted_to']}" if item.get("converted_to") else ""
            console.print(
                f"  [green]✓[/green] {item['path']}{dest}: {before_mb:.2f} MB → {after_mb:.2f} MB ({item['width']}x{item['height']})"
            )
    for err in res["errors"]:
        console.print(f"  [red]✗ {err['path']}: {err['error']}[/red]")


def main():
    cli()


if __name__ == "__main__":
    main()
