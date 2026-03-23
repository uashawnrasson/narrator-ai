"""CLI entry point for narrator.

Commands:
  init       Interactive setup — creates narrator.yaml and directories.
  run        Process pending transcript files.
  dashboard  Start the web dashboard.
  status     Show current configuration and file counts.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(
    name="narrator",
    help="Transform meeting transcripts into flowing narrative prose.",
)
console = Console()


def _find_config(dir: Path) -> Path:
    """Find narrator.yaml in dir or ~/.config/narrator/."""
    candidates = [
        dir / "narrator.yaml",
        Path.home() / ".config" / "narrator" / "narrator.yaml",
    ]
    for path in candidates:
        if path.exists():
            return path
    raise FileNotFoundError(f"narrator.yaml not found in {dir} or ~/.config/narrator/")


@app.command()
def init(
    dir: Path = typer.Option(Path.cwd(), help="Directory to create narrator.yaml in"),
) -> None:
    """Set up narrator with interactive configuration."""
    config_path = dir / "narrator.yaml"
    if config_path.exists():
        console.print(f"[yellow]narrator.yaml already exists at {config_path}[/yellow]")
        raise typer.Exit(1)

    input_dir = typer.prompt("Where do your transcript files land?")
    output_dir = typer.prompt("Where should finished documents go?")
    provider = typer.prompt("LLM provider (openai/ollama)", default="openai")

    api_key_line = ""
    if provider == "openai":
        api_key = typer.prompt("OpenAI API key")
        api_key_line = f"  api_key: {api_key}"

    base_url_line = ""
    if provider == "ollama":
        base_url_line = "  base_url: http://localhost:11434/v1"

    model = "gpt-4.1-mini" if provider == "openai" else "llama3"

    config_content = f"""input:
  dir: {input_dir}
  formats: [txt, vtt, json]
  after_processing: move
  processed_dir: {input_dir}/done

output:
  adapter: local
  dir: {output_dir}
  filename_format: "{{date}}-{{topic}}"
  frontmatter: true

llm:
  provider: {provider}
  model: {model}
{api_key_line}
{base_url_line}

dashboard:
  port: 8000
  host: 127.0.0.1
"""
    dir.mkdir(parents=True, exist_ok=True)
    config_path.write_text(config_content)

    # Create input/output directories so the user can start immediately
    Path(input_dir).expanduser().mkdir(parents=True, exist_ok=True)
    Path(output_dir).expanduser().mkdir(parents=True, exist_ok=True)

    console.print(f"[green]Created {config_path}[/green]")
    console.print(f"[green]Created input directory: {input_dir}[/green]")
    console.print(f"[green]Created output directory: {output_dir}[/green]")
    console.print("\nDrop transcript files in your input directory, then run:")
    console.print("  [bold]narrator run[/bold]     # Process from CLI")
    console.print("  [bold]narrator dashboard[/bold] # Process from web UI")


@app.command()
def run(
    dir: Path = typer.Option(Path.cwd(), help="Directory containing narrator.yaml"),
    file: Optional[Path] = typer.Option(None, help="Process a specific file"),
    force: bool = typer.Option(False, help="Reprocess already-processed files"),
) -> None:
    """Process pending transcript files."""
    from narrator.config import load_config
    from narrator.processor import NarratorProcessor

    try:
        config_path = _find_config(dir)
    except FileNotFoundError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)

    config = load_config(config_path)
    processor = NarratorProcessor(config)

    async def _run():
        if file:
            from narrator.input.base import TranscriptFile
            tf = TranscriptFile(path=file, format=file.suffix.lstrip("."))
            result = await processor.process_file(tf)
            return [result]
        else:
            return await processor.process_all(force=force)

    results = asyncio.run(_run())

    if not results:
        console.print("[yellow]No files to process.[/yellow]")
        return

    succeeded = [r for r in results if r.success]
    failed = [r for r in results if not r.success]

    for r in succeeded:
        console.print(f"[green]OK[/green] {r.source_file} -> {r.output_path}")
    for r in failed:
        console.print(f"[red]FAIL[/red] {r.source_file}: {r.error}")

    console.print(f"\n{len(succeeded)} succeeded, {len(failed)} failed")


@app.command()
def dashboard(
    dir: Path = typer.Option(Path.cwd(), help="Directory containing narrator.yaml"),
) -> None:
    """Start the web dashboard."""
    import uvicorn
    from narrator.config import load_config
    from narrator.dashboard.app import create_app

    try:
        config_path = _find_config(dir)
    except FileNotFoundError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)

    config = load_config(config_path)
    app_instance = create_app(config)

    console.print("[bold]Narrator Dashboard[/bold]")
    console.print(f"http://{config.dashboard.host}:{config.dashboard.port}")

    uvicorn.run(
        app_instance,
        host=config.dashboard.host,
        port=config.dashboard.port,
        log_level="info",
    )


@app.command()
def status(
    dir: Path = typer.Option(Path.cwd(), help="Directory containing narrator.yaml"),
) -> None:
    """Show current status and configuration."""
    from narrator.config import load_config

    try:
        config_path = _find_config(dir)
    except FileNotFoundError as e:
        console.print(f"[red]Config not found: {e}[/red]")
        raise typer.Exit(1)

    config = load_config(config_path)

    # Count pending files in input directory
    input_dir = config.input.dir.expanduser()
    pending = 0
    if input_dir.exists():
        for fmt in config.input.formats:
            pending += len(list(input_dir.glob(f"*.{fmt}")))

    # Count output markdown files
    output_dir = config.output.dir.expanduser()
    output_count = len(list(output_dir.glob("*.md"))) if output_dir.exists() else 0

    table = Table(title="Narrator Status")
    table.add_column("Setting", style="bold")
    table.add_column("Value")
    table.add_row("Config", str(config_path))
    table.add_row("Input dir", str(config.input.dir))
    table.add_row("Output dir", str(config.output.dir))
    table.add_row("LLM", f"{config.llm.provider} / {config.llm.model}")
    table.add_row("Pending files", str(pending))
    table.add_row("Output files", str(output_count))

    console.print(table)
