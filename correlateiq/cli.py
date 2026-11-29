"""Command-line interface for CorrelateIQ."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from correlateiq.config import load_config
from correlateiq.ingest import check_readiness
from correlateiq.model import ReadinessMode
from correlateiq.pipeline import PipelineError, run_pipeline, write_pipeline_outputs

app = typer.Typer(
    name="correlateiq",
    help="Offline JMeter JTL-to-JMX correlation and parameterization tool.",
    no_args_is_help=True,
)


@app.command("check")
def check_cmd(
    file: Annotated[Path, typer.Argument(help="Path to a JMeter JTL file to validate.")],
) -> None:
    """Run readiness check on a JTL file and print the report."""
    report = check_readiness(file)
    typer.echo(f"File: {report.file_path}")
    typer.echo(f"Format: {report.detected_format.value}")
    typer.echo(f"Mode: {report.mode.value}")
    typer.echo(f"Samples: {report.sample_count} (subresults: {report.subresult_count})")
    typer.echo(
        "Checks: "
        f"responseData={report.has_response_data} ({report.samples_with_response_data}), "
        f"requestHeaders={report.has_request_headers} ({report.samples_with_request_headers}), "
        f"responseHeaders={report.has_response_headers} ({report.samples_with_response_headers}), "
        f"url={report.has_url}, "
        f"samplerData={report.has_sampler_data}"
    )
    if report.mode == ReadinessMode.REJECT:
        if report.missing_fields:
            typer.echo("Missing: " + ", ".join(report.missing_fields))
        for reason in report.reasons:
            typer.echo(f"Reason: {reason}")
        typer.echo(f"Guidance: {report.guidance}")
        typer.echo("Required JMeter properties:\n" + report.recommended_properties)
        raise typer.Exit(code=1)
    typer.echo(report.guidance)


@app.command("run")
def run_cmd(
    run1: Annotated[Path, typer.Option("--run1", help="Path to Run 1 XML JTL file.")],
    run2: Annotated[Path, typer.Option("--run2", help="Path to Run 2 XML JTL file.")],
    config: Annotated[
        Path | None, typer.Option("--config", help="Optional YAML config file.")
    ] = None,
    inputs: Annotated[
        Path | None, typer.Option("--inputs", help="Optional inputs CSV file.")
    ] = None,
    recorded_jmx: Annotated[
        Path | None,
        typer.Option(
            "--jmx",
            "--recorded-jmx",
            help="Optional non-correlated JMX used to map APIs into Transaction Controllers.",
        ),
    ] = None,
    out: Annotated[Path, typer.Option("--out", help="Output directory.")] = Path("./out"),
) -> None:
    """Run the full correlation pipeline and write final.jmx, users.csv, and reports."""
    cfg = load_config(config)
    try:
        result = run_pipeline(
            run1,
            run2,
            config=cfg,
            inputs_path=inputs,
            recorded_jmx_path=recorded_jmx,
        )
    except (PipelineError, ValueError) as exc:
        typer.echo(f"Pipeline stopped: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    written = write_pipeline_outputs(
        result,
        out,
        run1_path=run1,
        run2_path=run2,
        recorded_jmx_path=recorded_jmx,
        param_mode=cfg.parameterization.mode,
    )
    typer.echo(
        f"Kept {len(result.run1_kept)}/{result.run1_requests_total} requests | "
        f"Correlations: {len(result.correlations)} | "
        f"Parameters: {len(result.parameters)} | "
        f"Transactions: {len(result.transactions)}"
    )
    for name, path in written.items():
        typer.echo(f"Wrote {name}: {path}")


@app.command("serve")
def serve_cmd(
    host: Annotated[str, typer.Option("--host", help="Bind host.")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="Bind port.")] = 8000,
) -> None:
    """Start the FastAPI backend and UI server."""
    import sys

    import uvicorn

    repo_root = str(Path(__file__).resolve().parent.parent)
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    uvicorn.run("api.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    app()
