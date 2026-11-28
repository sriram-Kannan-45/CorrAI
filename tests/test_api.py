"""Milestone 5 tests: FastAPI endpoints, background job runner, approvals, downloads, deletion."""

from __future__ import annotations

import time
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from api.main import create_app
from fixtures.generator import generate_standard_fixtures


def _wait_for_job(client: TestClient, job_id: str, timeout_s: float = 10.0) -> dict[str, Any]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200
        data: dict[str, Any] = resp.json()
        if data["status"] in {"review", "done", "failed"}:
            return data
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish within {timeout_s}s")


def test_api_end_to_end_project_job_approve_regenerate_download_delete(tmp_path: Path) -> None:
    fixtures = generate_standard_fixtures(tmp_path / "fx")
    app = create_app(data_dir=tmp_path / "data")

    with TestClient(app) as client:
        # 1. Create and list projects
        p_resp = client.post("/api/projects", json={"name": "Shop Demo"})
        assert p_resp.status_code == 201
        project_id = p_resp.json()["id"]

        list_resp = client.get("/api/projects")
        assert list_resp.status_code == 200
        assert len(list_resp.json()) == 1

        # 2. Upload run1 + run2 + inputs.csv
        with (
            fixtures["run1"].open("rb") as f1,
            fixtures["run2"].open("rb") as f2,
            fixtures["inputs"].open("rb") as f3,
        ):
            j_resp = client.post(
                f"/api/projects/{project_id}/jobs",
                files={
                    "run1": ("run1.xml", f1, "application/xml"),
                    "run2": ("run2.xml", f2, "application/xml"),
                    "inputs": ("inputs.csv", f3, "text/csv"),
                },
            )
        assert j_resp.status_code == 201
        job = j_resp.json()
        job_id = job["id"]
        assert job["mode"] == "FULL"
        assert job["readiness_run1"]["sample_count"] == 8

        # 3. Save config and run pipeline
        cfg_resp = client.post(
            f"/api/jobs/{job_id}/config",
            json={"think_time_gap_ms": 3000, "mask_sensitive": True},
        )
        assert cfg_resp.status_code == 200

        run_resp = client.post(f"/api/jobs/{job_id}/run")
        assert run_resp.status_code == 200

        done_job = _wait_for_job(client, job_id)
        assert done_job["status"] == "done"
        assert done_job["summary"]["requests_kept"] == 4
        assert done_job["summary"]["requests_filtered"] == 4
        assert done_job["summary"]["correlations_approved"] == 2
        assert done_job["summary"]["parameters_count"] == 1
        assert done_job["summary"]["transactions_count"] == 2

        # 4. List correlations and verify sensitive masking (DC_csrfToken masked!)
        corrs_resp = client.get(f"/api/jobs/{job_id}/correlations")
        assert corrs_resp.status_code == 200
        corrs = corrs_resp.json()
        by_var = {c["var_name"]: c for c in corrs}
        assert by_var["DC_csrfToken"]["is_sensitive"] is True
        assert by_var["DC_csrfToken"]["sample_run1"] == "AB1***"
        assert "AB12" not in by_var["DC_csrfToken"]["context_snippet"]

        # 5. Reject DC_csrfToken and regenerate JMX using approved items only
        csrf_cid = by_var["DC_csrfToken"]["id"]
        patch_resp = client.patch(
            f"/api/jobs/{job_id}/correlations/{csrf_cid}",
            json={"status": "rejected"},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["status"] == "rejected"

        regen_resp = client.post(f"/api/jobs/{job_id}/regenerate")
        assert regen_resp.status_code == 200
        assert regen_resp.json()["summary"]["correlations_approved"] == 1

        # Download JMX and confirm only DC_orderId remains correlated
        jmx_resp = client.get(f"/api/jobs/{job_id}/download/final.jmx")
        assert jmx_resp.status_code == 200
        assert "${DC_orderId}" in jmx_resp.text
        assert "${DC_csrfToken}" not in jmx_resp.text

        # Re-approve DC_csrfToken and regenerate
        assert (
            client.patch(
                f"/api/jobs/{job_id}/correlations/{csrf_cid}",
                json={"status": "approved"},
            ).status_code
            == 200
        )
        assert client.post(f"/api/jobs/{job_id}/regenerate").status_code == 200

        # 6. Download all artifacts including structured bundle.zip
        for fname in ("final.jmx", "users.csv", "report.html", "report.csv"):
            dl = client.get(f"/api/jobs/{job_id}/download/{fname}")
            assert dl.status_code == 200
            assert len(dl.content) > 0

        bundle = client.get(f"/api/jobs/{job_id}/download/bundle.zip")
        assert bundle.status_code == 200
        with zipfile.ZipFile(BytesIO(bundle.content)) as zf:
            assert set(zf.namelist()) == {
                "enhanced script/final.jmx",
                "enhanced script/data/users.csv",
                "log/run1.xml",
                "log/run2.xml",
                "report.html",
                "report.csv",
            }

        # 7. Delete job (privacy cleanup)
        del_resp = client.delete(f"/api/jobs/{job_id}")
        assert del_resp.status_code == 204
        assert client.get(f"/api/jobs/{job_id}").status_code == 404
        assert not (tmp_path / "data" / project_id / job_id).exists()


def test_api_rejects_csv_upload_readiness(tmp_path: Path) -> None:
    fixtures = generate_standard_fixtures(tmp_path / "fx")
    app = create_app(data_dir=tmp_path / "data")

    with TestClient(app) as client:
        pid = client.post("/api/projects", json={"name": "Bad Upload"}).json()["id"]
        with fixtures["negative_csv"].open("rb") as f1, fixtures["run2"].open("rb") as f2:
            resp = client.post(
                f"/api/projects/{pid}/jobs",
                files={
                    "run1": ("run1.xml", f1, "text/csv"),
                    "run2": ("run2.xml", f2, "application/xml"),
                },
            )
        assert resp.status_code == 201
        job = resp.json()
        assert job["mode"] == "REJECT"
        assert job["status"] == "failed"
        assert "CSV JTL" in job["readiness_run1"]["reasons"][0]
        assert client.post(f"/api/jobs/{job['id']}/run").status_code == 400


def test_api_suggest_and_promote_parameters_after_run(tmp_path: Path) -> None:
    fixtures = generate_standard_fixtures(tmp_path / "fx")
    app = create_app(data_dir=tmp_path / "data")

    with TestClient(app) as client:
        pid = client.post("/api/projects", json={"name": "No CSV Upload"}).json()["id"]
        with fixtures["run1"].open("rb") as f1, fixtures["run2"].open("rb") as f2:
            job = client.post(
                f"/api/projects/{pid}/jobs",
                files={
                    "run1": ("run1.xml", f1, "application/xml"),
                    "run2": ("run2.xml", f2, "application/xml"),
                },
            ).json()
        job_id = job["id"]

        # Suggest inputs before running (includes form inputs like user=alice/bob)
        sug_resp = client.get(f"/api/jobs/{job_id}/suggest-inputs")
        assert sug_resp.status_code == 200
        suggestions = sug_resp.json()
        assert any(s["run1_value"] == "alice" and s["run2_value"] == "bob" for s in suggestions)

        # Run without inputs -> parameters_count starts at 0, suggested_inputs still available
        assert client.post(f"/api/jobs/{job_id}/run").status_code == 200
        done = _wait_for_job(client, job_id)
        assert done["summary"]["parameters_count"] == 0
        assert any(
            s["run1_value"] == "alice" and s["run2_value"] == "bob"
            for s in done["suggested_inputs"]
        )

        # Parameterize via PUT /parameters in CSV mode first
        csv_resp = client.put(
            f"/api/jobs/{job_id}/parameters",
            json={
                "param_mode": "csv",
                "user_inputs": [
                    {
                        "field": "username",
                        "run1_value": "alice",
                        "run2_value": "bob",
                        "where_used": "POST /login",
                    }
                ],
            },
        )
        assert csv_resp.status_code == 200
        assert csv_resp.json()["summary"]["parameters_count"] == 1
        assert "alice\n" in csv_resp.json()["users_csv_preview"]

        # Switch to UDV mode via PUT /parameters (CSV must be excluded)
        udv_resp = client.put(
            f"/api/jobs/{job_id}/parameters",
            json={
                "param_mode": "udv",
                "user_inputs": [
                    {
                        "field": "username",
                        "run1_value": "alice",
                        "run2_value": "bob",
                        "where_used": "POST /login",
                    }
                ],
            },
        )
        assert udv_resp.status_code == 200
        assert udv_resp.json()["param_mode"] == "udv"
        jmx = client.get(f"/api/jobs/{job_id}/download/final.jmx").text
        assert "${DP_username}" in jmx
        assert "CSVDataSet" not in jmx
        assert "DP_username" in jmx
        udv_bundle = client.get(f"/api/jobs/{job_id}/download/bundle.zip")
        with zipfile.ZipFile(BytesIO(udv_bundle.content)) as zf:
            assert "enhanced script/data/users.csv" not in zf.namelist()
