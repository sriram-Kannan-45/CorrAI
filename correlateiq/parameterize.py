"""Step 7: Parameterize user-supplied input values into CSV variables and users.csv."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from correlateiq.extractors import _replace_value_in_request, to_snake_var_name
from correlateiq.model import (
    Diff,
    DiffClassification,
    Parameter,
    Request,
    UserInputRow,
)


def to_param_var_name(raw_field: str) -> str:
    """Format a user-input field name with the lowercase `dp_` snake_case prefix."""
    return to_snake_var_name(raw_field, prefix="dp_")


def parse_inputs_csv(csv_path: str | Path) -> list[UserInputRow]:
    """Parse an inputs CSV file (`field,run1_value,run2_value[,where_used]`)."""
    path = Path(csv_path)
    text = path.read_text(encoding="utf-8-sig")
    return parse_inputs_csv_text(text)


def parse_inputs_csv_text(csv_text: str) -> list[UserInputRow]:
    """Parse CSV text into UserInputRow records."""
    rows: list[UserInputRow] = []
    if not csv_text.strip():
        return rows
    reader = csv.DictReader(io.StringIO(csv_text))
    for raw in reader:
        norm = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        field = norm.get("field", "")
        r1 = norm.get("run1_value", "")
        r2 = norm.get("run2_value", "")
        where = norm.get("where_used", "")
        if field and (r1 or r2):
            rows.append(
                UserInputRow(field=field, run1_value=r1, run2_value=r2, where_used=where)
            )
    return rows


def parameterize_requests(
    requests: list[Request],
    diffs: list[Diff],
    user_inputs: list[UserInputRow],
) -> tuple[list[Parameter], list[Request], str]:
    """Replace user-input values with `${field}` and generate `users.csv` content."""
    updated = [r.model_copy(deep=True) for r in requests]
    pos_by_index = {r.index: pos for pos, r in enumerate(updated)}
    params_by_field: dict[str, Parameter] = {}

    # 1. Apply from USER_INPUT diffs
    for diff in diffs:
        if diff.ignored or diff.classification != DiffClassification.USER_INPUT:
            continue
        field = to_param_var_name(diff.field_name)
        token = f"${{{field}}}"
        idx = diff.run1_request_index
        pos = pos_by_index.get(idx)
        if pos is not None:
            updated[pos] = _replace_value_in_request(
                updated[pos], diff.run1_value, token, location_hint=diff.location
            )
        if field not in params_by_field:
            params_by_field[field] = Parameter(
                id=f"param_{field}",
                field=field,
                run1_value=diff.run1_value,
                run2_value=diff.run2_value or diff.run1_value,
                used_in_requests=[idx],
                reason=diff.reason or f"User input parameter '{field}' from inputs sheet.",
            )
        elif idx not in params_by_field[field].used_in_requests:
            params_by_field[field].used_in_requests.append(idx)

    # 2. Also ensure any user_inputs row matching a request value (even if identical across runs)
    for row in user_inputs:
        if not row.run1_value:
            continue
        field = to_param_var_name(row.field)
        token = f"${{{field}}}"
        used_indices: list[int] = list(
            params_by_field[field].used_in_requests if field in params_by_field else []
        )
        for pos, req in enumerate(updated):
            if row.where_used:
                needle = row.where_used.lower().strip()
                hay = f"{req.method} {req.path} {req.raw_url} {req.label}".lower()
                if needle not in hay and req.path.lower() not in needle:
                    continue
            before = req.model_dump()
            # Replace in body/form/query first without altering route paths (e.g. /admin/login)
            after_req = _replace_value_in_request(
                req, row.run1_value, token, replace_path=False
            )
            if after_req.model_dump() == before:
                after_req = _replace_value_in_request(
                    req, row.run1_value, token, replace_path=True
                )
            if after_req.model_dump() != before:
                updated[pos] = after_req
                if req.index not in used_indices:
                    used_indices.append(req.index)

        if field not in params_by_field and used_indices:
            params_by_field[field] = Parameter(
                id=f"param_{field}",
                field=field,
                run1_value=row.run1_value,
                run2_value=row.run2_value or row.run1_value,
                used_in_requests=sorted(used_indices),
                reason=f"User input parameter '{field}' matched in request payload.",
            )

    parameters = list(params_by_field.values())
    users_csv = render_users_csv(parameters)
    return parameters, updated, users_csv


def render_users_csv(parameters: list[Parameter]) -> str:
    """Render `users.csv` with variable names header and run1/run2 value rows."""
    if not parameters:
        return ""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([p.field for p in parameters])
    writer.writerow([p.run1_value for p in parameters])
    writer.writerow([p.run2_value for p in parameters])
    return buf.getvalue()
