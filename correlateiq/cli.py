"""Command-line interface for CorrelateIQ."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from correlateiq.config import load_config
from correlateiq.ingest import check_readiness
from correlateiq.model import ReadinessMode
from correlateiq.pipeline import (
    PipelineError,
    inspect_filters_for_runs,
    run_pipeline,
    write_pipeline_outputs,
)
from correlateiq.realtime import run_ndjson_worker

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
    run2: Annotated[
        Path | None,
        typer.Option("--run2", help="Path to Run 2 XML JTL file (defaults to Run 1 if omitted)."),
    ] = None,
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
    auto_inputs: Annotated[
        bool,
        typer.Option(
            "--auto-inputs/--no-auto-inputs",
            help="Automatically detect and parameterize login/form/JSON user inputs (username, password, etc.).",  # noqa: E501
        ),
    ] = True,
    same_value: Annotated[
        bool | None,
        typer.Option(
            "--same-value/--no-same-value",
            help="Detect server-sourced and daily dynamic values even when identical in both runs.",
        ),
    ] = None,
    out: Annotated[Path, typer.Option("--out", help="Output directory.")] = Path("./out"),
) -> None:
    """Run the full correlation pipeline and write final.jmx, users.csv, and reports."""
    cfg = load_config(config)
    if same_value is not None:
        cfg = cfg.model_copy(
            update={
                "correlation": cfg.correlation.model_copy(
                    update={"detect_same_value_tokens": same_value}
                )
            }
        )
    effective_run2 = run2 if run2 is not None else run1
    try:
        result = run_pipeline(
            run1,
            effective_run2,
            config=cfg,
            inputs_path=inputs,
            recorded_jmx_path=recorded_jmx,
            auto_inputs=auto_inputs,
        )
    except (PipelineError, ValueError) as exc:
        typer.echo(f"Pipeline stopped: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    written = write_pipeline_outputs(
        result,
        out,
        run1_path=run1,
        run2_path=effective_run2,
        recorded_jmx_path=recorded_jmx,
        param_mode=cfg.parameterization.mode,
        csv_filename=cfg.parameterization.csv_filename,
    )
    typer.echo(
        f"Kept {len(result.run1_kept)}/{result.run1_requests_total} requests | "
        f"Correlations: {len(result.correlations)} | "
        f"Parameters: {len(result.parameters)} | "
        f"Transactions: {len(result.transactions)}"
    )
    for name, path in written.items():
        typer.echo(f"Wrote {name}: {path}")


@app.command("inspect-filters")
def inspect_filters_cmd(
    run1: Annotated[Path, typer.Option("--run1", help="Path to Run 1 XML JTL file.")],
    run2: Annotated[
        Path | None,
        typer.Option("--run2", help="Optional Run 2 XML JTL file (defaults to Run 1)."),
    ] = None,
    config: Annotated[
        Path | None, typer.Option("--config", help="Optional YAML config file.")
    ] = None,
    as_json: Annotated[
        bool,
        typer.Option("--json", help="Print structured JSON summary for hosts and filters."),
    ] = False,
) -> None:
    """Inspect discovered hosts and filter impact after loading Run 1 and Run 2 XML JTLs."""
    cfg = load_config(config)
    summary = inspect_filters_for_runs(run1, run2, config=cfg)
    if as_json:
        typer.echo(json.dumps(summary))
        return
    typer.echo(
        f"Run 1 kept {summary['kept_run1']}/{summary['total_run1']} | "
        f"Run 2 kept {summary['kept_run2']}/{summary['total_run2']} | "
        f"Alignment: {'PASS' if summary['alignment_passed'] else 'FAIL'} "
        f"({summary['alignment_confidence'] * 100:.0f}%)"
    )
    for h in summary["hosts"]:
        typer.echo(
            f"  - {h['host']} [{h['status']}]: kept={h['kept_count']}, "
            f"filtered={h['filtered_count']} ({', '.join(h['methods'])})"
        )


@app.command("live-worker")
def live_worker_cmd(
    config: Annotated[
        Path | None, typer.Option("--config", help="Optional YAML config file.")
    ] = None,
    same_value: Annotated[
        bool | None,
        typer.Option(
            "--same-value/--no-same-value",
            help="Enable or disable real-time dynamic correlation.",
        ),
    ] = None,
) -> None:
    """Start the persistent NDJSON real-time correlation worker for JMeter recording."""
    cfg = load_config(config)
    if same_value is not None:
        cfg = cfg.model_copy(
            update={
                "correlation": cfg.correlation.model_copy(
                    update={"detect_same_value_tokens": same_value}
                )
            }
        )
    run_ndjson_worker(config=cfg)


if __name__ == "__main__":
    app()
