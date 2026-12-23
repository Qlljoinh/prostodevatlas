"""Entry point of the ``prosto-dev-atlas`` command."""

from __future__ import annotations

import sys
from typing import Annotated

import typer
from prostodevatlas_core import __version__

from prostodevatlas_cli.commands.analyze import analyze
from prostodevatlas_cli.messages import text

app = typer.Typer(
    help=text("app_help"), no_args_is_help=True, add_completion=False, rich_markup_mode=None
)
app.command(help=text("analyze_help"))(analyze)


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"ProstoDevAtlas {__version__}")
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_print_version, is_eager=True, help=text("version_help")
        ),
    ] = False,
) -> None:
    pass


def run() -> None:
    for stream in (sys.stdout, sys.stderr):
        # A Windows console may not know a character from a file name; never crash on it.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    app()
