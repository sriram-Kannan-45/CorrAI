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

        # 4. List correlations and verify sensitive masking (dc_csrf_token masked!)
        corrs_resp = client.get(f"/api/jobs/{job_id}/correlations")
        assert corrs_resp.status_code == 200
        corrs = corrs_resp.json()
        by_var = {c["var_name"]: c for c in corrs}
        assert by_var["dc_csrf_token"]["is_sensitive"] is True
        assert by_var["dc_csrf_token"]["sample_run1"] == "AB1***"
        assert "AB12" not in by_var["dc_csrf_token"]["context_snippet"]

        # 5. Reject dc_csrf_token and regenerate JMX using approved items only
        csrf_cid = by_var["dc_csrf_token"]["id"]
        patch_resp = client.patch(
            f"/api/jobs/{job_id}/correlations/{csrf_cid}",
            json={"status": "rejected"},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["status"] == "rejected"

        regen_resp = client.post(f"/api/jobs/{job_id}/regenerate")
        assert regen_resp.status_code == 200
        assert regen_resp.json()["summary"]["correlations_approved"] == 1

        # Download JMX and confirm only dc_order_id remains correlated
        jmx_resp = client.get(f"/api/jobs/{job_id}/download/final.jmx")
        assert jmx_resp.status_code == 200
        assert "${dc_order_id}" in jmx_resp.text
        assert "${dc_csrf_token}" not in jmx_resp.text

        # Re-approve dc_csrf_token and regenerate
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
        assert "${dp_username}" in jmx
        assert "CSVDataSet" not in jmx
        assert "dp_username" in jmx
        udv_bundle = client.get(f"/api/jobs/{job_id}/download/bundle.zip")
        with zipfile.ZipFile(BytesIO(udv_bundle.content)) as zf:
            assert "enhanced script/data/users.csv" not in zf.namelist()


def test_api_full_crud_projects_correlations_parameters_transactions(tmp_path: Path) -> None:
    fixtures = generate_standard_fixtures(tmp_path / "fx")
    app = create_app(data_dir=tmp_path / "data")

    with TestClient(app) as client:
        # 1. Project Create -> Read -> Update -> Delete
        assert client.post("/api/projects", json={"name": "   "}).status_code == 422
        p_create = client.post("/api/projects", json={"name": "CRUD Project"})
        assert p_create.status_code == 201
        pid = p_create.json()["id"]

        p_patch = client.patch(f"/api/projects/{pid}", json={"name": "CRUD Project Renamed"})
        assert p_patch.status_code == 200
        assert p_patch.json()["name"] == "CRUD Project Renamed"

        # 2. Job Create & Run
        with (
            fixtures["run1"].open("rb") as f1,
            fixtures["run2"].open("rb") as f2,
            fixtures["inputs"].open("rb") as f3,
        ):
            job_id = client.post(
                f"/api/projects/{pid}/jobs",
                files={
                    "run1": ("run1.xml", f1, "application/xml"),
                    "run2": ("run2.xml", f2, "application/xml"),
                    "inputs": ("inputs.csv", f3, "text/csv"),
                },
            ).json()["id"]

        assert client.post(f"/api/jobs/{job_id}/run").status_code == 200
        done = _wait_for_job(client, job_id)
        assert done["summary"]["parameters_count"] == 1

        # 3. Correlation Create -> Read -> Delete
        corr_create = client.post(
            f"/api/jobs/{job_id}/correlations",
            json={
                "var_name": "customSession",
                "source_request_index": 0,
                "extractor_type": "RegexExtractor",
                "expression": "token=([a-z0-9]+)",
                "scope_target": "body",
            },
        )
        assert corr_create.status_code == 201
        new_corr = corr_create.json()
        assert new_corr["var_name"] == "dc_custom_session"
        listed_corrs = client.get(f"/api/jobs/{job_id}/correlations").json()
        assert any(c["id"] == new_corr["id"] for c in listed_corrs)
        assert "dc_custom_session" in client.get(f"/api/jobs/{job_id}/download/final.jmx").text

        corr_del = client.delete(f"/api/jobs/{job_id}/correlations/{new_corr['id']}")
        assert corr_del.status_code == 204
        after_del = client.get(f"/api/jobs/{job_id}/correlations").json()
        assert all(c["id"] != new_corr["id"] for c in after_del)
        assert "dc_custom_session" not in client.get(f"/api/jobs/{job_id}/download/final.jmx").text

        # 4. Parameter Delete reverts USER_INPUT diff and clears users.csv
        param_clear = client.put(
            f"/api/jobs/{job_id}/parameters",
            json={"param_mode": "csv", "user_inputs": []},
        )
        assert param_clear.status_code == 200
        assert param_clear.json()["summary"]["parameters_count"] == 0
        assert param_clear.json()["users_csv_preview"] == ""
        assert "${dp_username}" not in client.get(f"/api/jobs/{job_id}/download/final.jmx").text

        # 5. Transaction Create -> Rename -> Delete
        tx_add = client.post(f"/api/jobs/{job_id}/transactions", json={"name": "T03_CustomStep"})
        assert tx_add.status_code == 201
        txs = tx_add.json()["transactions"]
        created_tx = next(t for t in txs if t["name"] == "T03_CustomStep")
        tx_del = client.delete(f"/api/jobs/{job_id}/transactions/{created_tx['id']}")
        assert tx_del.status_code == 200
        assert all(t["id"] != created_tx["id"] for t in tx_del.json()["transactions"])

        # 6. Project Delete cascades jobs and removes project directory
        proj_del = client.delete(f"/api/projects/{pid}")
        assert proj_del.status_code == 204
        assert client.get(f"/api/jobs/{job_id}").status_code == 404
        assert client.get("/api/projects").json() == []
        assert not (tmp_path / "data" / pid).exists()


def test_api_recorded_jmx_maps_transactions_and_rejects_invalid_jmx(tmp_path: Path) -> None:
    fixtures = generate_standard_fixtures(tmp_path / "fx")
    recorded_jmx = """<?xml version="1.0" encoding="UTF-8"?>
<jmeterTestPlan version="1.2" properties="5.0" jmeter="5.6.3">
  <hashTree>
    <TestPlan testname="Plan" enabled="true"/>
    <hashTree>
      <ThreadGroup testname="TG" enabled="true"/>
      <hashTree>
        <TransactionController testname="TX_01_LaunchLogin" enabled="true"/>
        <hashTree>
          <HTTPSamplerProxy testname="login_page" enabled="true">
            <stringProp name="HTTPSampler.method">GET</stringProp>
            <stringProp name="HTTPSampler.path">/login</stringProp>
          </HTTPSamplerProxy>
          <hashTree/>
        </hashTree>
        <TransactionController testname="TX_02_DoLogin" enabled="true"/>
        <hashTree>
          <HTTPSamplerProxy testname="login_post" enabled="true">
            <stringProp name="HTTPSampler.method">POST</stringProp>
            <stringProp name="HTTPSampler.path">/login</stringProp>
          </HTTPSamplerProxy>
          <hashTree/>
        </hashTree>
        <TransactionController testname="TX_03_OrderFlow" enabled="true"/>
        <hashTree>
          <HTTPSamplerProxy testname="order_post" enabled="true">
            <stringProp name="HTTPSampler.method">POST</stringProp>
            <stringProp name="HTTPSampler.path">/api/order</stringProp>
          </HTTPSamplerProxy>
          <hashTree/>
          <HTTPSamplerProxy testname="order_get" enabled="true">
            <stringProp name="HTTPSampler.method">GET</stringProp>
            <stringProp name="HTTPSampler.path">/api/order/888</stringProp>
          </HTTPSamplerProxy>
          <hashTree/>
        </hashTree>
      </hashTree>
    </hashTree>
  </hashTree>
</jmeterTestPlan>
"""
    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as client:
        pid = client.post("/api/projects", json={"name": "Recorded JMX Flow"}).json()["id"]

        # Reject invalid JMX upload
        with fixtures["run1"].open("rb") as f1, fixtures["run2"].open("rb") as f2:
            bad_resp = client.post(
                f"/api/projects/{pid}/jobs",
                files={
                    "run1": ("run1.xml", f1, "application/xml"),
                    "run2": ("run2.xml", f2, "application/xml"),
                    "recorded_jmx": ("bad.jmx", b"<notAJmx/>", "application/xml"),
                },
            )
        assert bad_resp.status_code == 422

        # Upload valid non-correlated JMX alongside run1 and run2
        with fixtures["run1"].open("rb") as f1, fixtures["run2"].open("rb") as f2:
            ok_resp = client.post(
                f"/api/projects/{pid}/jobs",
                files={
                    "run1": ("run1.xml", f1, "application/xml"),
                    "run2": ("run2.xml", f2, "application/xml"),
                    "recorded_jmx": (
                        "recorded.jmx",
                        recorded_jmx.encode("utf-8"),
                        "application/xml",
                    ),
                },
            )
        assert ok_resp.status_code == 201
        job = ok_resp.json()
        assert job["has_recorded_jmx"] is True
        job_id = job["id"]

        assert client.post(f"/api/jobs/{job_id}/run").status_code == 200
        done = _wait_for_job(client, job_id)
        assert done["recorded_jmx_matched"] == 4
        assert [(tx["name"], tx["request_indices"]) for tx in done["transactions"]] == [
            ("TX_01_LaunchLogin", [0]),
            ("TX_02_DoLogin", [1]),
            ("TX_03_OrderFlow", [2, 3]),
        ]

        jmx_text = client.get(f"/api/jobs/{job_id}/download/final.jmx").text
        assert 'testname="TX_01_LaunchLogin"' in jmx_text
        assert 'testname="TX_02_DoLogin"' in jmx_text
        assert 'testname="TX_03_OrderFlow"' in jmx_text

        bundle = client.get(f"/api/jobs/{job_id}/download/bundle.zip")
        with zipfile.ZipFile(BytesIO(bundle.content)) as zf:
            assert "recorded script/recorded.jmx" in zf.namelist()


def test_api_suggests_and_parameterizes_static_json_base64_credentials(tmp_path: Path) -> None:
    jtl_xml = """<?xml version="1.0" encoding="UTF-8"?>
<testResults version="1.2">
<httpSample t="80" lt="80" ts="1700000000000" s="true" lb="/login" rc="200" rm="OK">
  <responseHeader class="java.lang.String">HTTP/1.1 200 OK
Content-Type: application/json
</responseHeader>
  <requestHeader class="java.lang.String">Host: api.demo.local
Content-Type: text/plain;charset=UTF-8
</requestHeader>
  <responseData class="java.lang.String">ok</responseData>
  <method class="java.lang.String">POST</method>
  <queryString class="java.lang.String"></queryString>
  <java.net.URL>https://api.demo.local/login</java.net.URL>
  <samplerData class="java.lang.String">POST https://api.demo.local/login

POST data:
{"username":"admin","password":"YWRtaW4="}

[no cookies]
</samplerData>
</httpSample>
</testResults>
"""
    app = create_app(data_dir=tmp_path / "data")
    with TestClient(app) as client:
        pid = client.post("/api/projects", json={"name": "JSON Creds Demo"}).json()["id"]
        job_id = client.post(
            f"/api/projects/{pid}/jobs",
            files={
                "run1": ("r1.xml", jtl_xml.encode("utf-8"), "application/xml"),
                "run2": ("r2.xml", jtl_xml.encode("utf-8"), "application/xml"),
            },
        ).json()["id"]

        sug = client.get(f"/api/jobs/{job_id}/suggest-inputs")
        assert sug.status_code == 200
        fields = {(s["field"], s["run1_value"], s["run2_value"]) for s in sug.json()}
        assert ("username", "admin", "admin") in fields
        assert ("password", "YWRtaW4=", "YWRtaW4=") in fields

        # Save suggested inputs like Wizard Step 3 and run
        assert (
            client.post(
                f"/api/jobs/{job_id}/config",
                json={"user_inputs": sug.json(), "param_mode": "csv"},
            ).status_code
            == 200
        )
        assert client.post(f"/api/jobs/{job_id}/run").status_code == 200
        done = _wait_for_job(client, job_id)
        assert done["summary"]["parameters_count"] == 2
        jmx = client.get(f"/api/jobs/{job_id}/download/final.jmx").text
        assert '{"username":"${dp_username}","password":"${dp_password}"}' in jmx
        csv_txt = client.get(f"/api/jobs/{job_id}/download/users.csv").text
        assert "dp_username,dp_password" in csv_txt
        assert "admin,YWRtaW4=" in csv_txt
