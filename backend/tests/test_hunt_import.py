"""Fictional import fixtures; no network, provider or live database."""
from io import BytesIO
from unittest.mock import Mock
from uuid import uuid4
import zipfile
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hunt_import import HuntImportError, isolated_import_enabled, preview_hunt_import

OWNER, CLIENT, JOB, REQUEST = map(str, (uuid4() for _ in range(4)))
ROOT = f"/clients/{CLIENT}/jobs/{JOB}/hunt/import"


def csv_rows(count=50):
    return ("source_url,source_title\n" + "".join(
        f"https://linkedin.com/in/fictional-{i},Fictional candidate {i}\n" for i in range(count))).encode()


def xlsx_rows(count=50, formula=False, hidden=False):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["source_url", "source_title"])
    for i in range(count):
        sheet.append([f"https://linkedin.com/in/fictional-{i}", "=1+1" if formula and i == 0 else f"Fictional candidate {i}"])
    if hidden:
        sheet.row_dimensions[2].hidden = True
    out = BytesIO()
    workbook.save(out)
    return out.getvalue()


@pytest.mark.parametrize("data,kind", [(csv_rows(), "csv"), (xlsx_rows(), "xlsx")])
def test_fifty_profiles_are_canonical_and_unverified(data, kind):
    items = preview_hunt_import(data, kind)
    assert len(items) == 50
    assert items[0] == {"source_url": "https://www.linkedin.com/in/fictional-0/", "source_title": "Fictional candidate 0"}


@pytest.mark.parametrize("data,kind", [
    (csv_rows(51), "csv"),
    (b"source_url,source_title\nhttps://linkedin.com/in/x,One\nhttps://www.linkedin.com/in/x/,Two\n", "csv"),
    (b"source_url,source_title\nhttps://evil.test/in/x,One\n", "csv"),
    (b"source_url,source_title\nhttps://linkedin.com/in/x,=1+1\n", "csv"),
    (b"source_url,source_title,extra\n", "csv"),
    (xlsx_rows(1, formula=True), "xlsx"),
    (xlsx_rows(1, hidden=True), "xlsx"),
    (b"x" * (256 * 1024 + 1), "csv"),
])
def test_invalid_or_unsafe_files_fail_as_a_whole(data, kind):
    with pytest.raises(HuntImportError):
        preview_hunt_import(data, kind)


def test_workbook_expansion_is_bounded():
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/fake.xml", "x" * (2 * 1024 * 1024 + 1))
    with pytest.raises(HuntImportError):
        preview_hunt_import(out.getvalue(), "xlsx")


def test_many_tiny_csv_rows_fail_before_collecting_unbounded_rows():
    with pytest.raises(HuntImportError, match="1 to 50 rows"):
        preview_hunt_import(b"source_url,source_title\n" + b"\n" * 100000, "csv")


def test_external_workbook_link_is_rejected():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["source_url", "source_title"])
    sheet.append(["https://linkedin.com/in/fictional", "Fictional person"])
    sheet["A2"].hyperlink = "https://example.test/fictional"
    output = BytesIO()
    workbook.save(output)
    with pytest.raises(HuntImportError):
        preview_hunt_import(output.getvalue(), "xlsx")


def test_isolation_gate_fails_closed_for_hosted_proxied_or_remote(monkeypatch):
    import os
    for key in list(os.environ):
        if key.startswith(("RAILWAY_", "VERCEL_", "RENDER_")) or key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HUNT_IMPORT_ENABLED", "true")
    monkeypatch.setenv("HUNT_IMPORT_ISOLATED_LOCAL_ONLY", "true")
    monkeypatch.setenv("HUNT_IMPORT_LOCAL_SUPABASE_PORT", "55421")
    assert isolated_import_enabled("http://127.0.0.1:55421", "http://localhost:3000")
    assert not isolated_import_enabled("https://production.example.test", "http://localhost:3000")
    assert not isolated_import_enabled("http://127.0.0.1:55421", "https://staging.example.test")
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "fictional")
    assert not isolated_import_enabled("http://127.0.0.1:55421", "http://localhost:3000")


@pytest.fixture
def api(cloud_app, monkeypatch):
    monkeypatch.setenv("HUNT_ENABLED", "true")
    monkeypatch.setattr(cloud_app, "isolated_import_enabled", lambda *args: True)
    monkeypatch.setitem(cloud_app.app.dependency_overrides, cloud_app.identity, lambda: (OWNER, "fictional-token"))
    monkeypatch.setattr(cloud_app, "client_access", Mock())
    role = {"id": JOB, "client_id": CLIENT, "owner_id": OWNER, "status": "Active"}
    def reply(method, path, token, **kwargs):
        if path.endswith("import_hunt_candidates"):
            return {"request_id": REQUEST, "created": 50, "duplicates": 0}
        if path.endswith("list_hunt_import_history"):
            return {"events": []}
        return [role]
    cloud = Mock(side_effect=reply)
    monkeypatch.setattr(cloud_app, "cloud", cloud)
    return cloud_app, TestClient(cloud_app.app), cloud


def test_preview_and_commit_use_authorized_job_and_no_store(api):
    module, client, cloud = api
    result = client.post(ROOT + "/preview?kind=csv", content=csv_rows(), headers={"content-type": "application/octet-stream"})
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    items = result.json()["items"]
    result = client.post(ROOT + "/commit", json={"request_id": REQUEST, "items": items})
    assert result.status_code == 200 and result.json() == {"request_id": REQUEST, "created": 50, "duplicates": 0}
    assert cloud.call_args.kwargs["json"]["p_items"] == items


def test_candidate_import_audit_is_scoped_and_fails_closed(api):
    module, client, cloud = api
    original = cloud.side_effect
    candidate = "10000000-0000-4000-8000-000000000020"
    def reply(method, path, token, **kwargs):
        if path.endswith("get_hunt_import_batch_items"):
            return {"available": True, "items": [{"candidate_id": candidate, "created": True}]}
        return original(method, path, token, **kwargs)
    cloud.side_effect = reply
    url = ROOT + "/history/" + REQUEST + "/items"
    result = client.get(url)
    assert result.status_code == 200 and result.json()["items"][0]["candidate_id"] == candidate
    assert result.headers["cache-control"] == "no-store"
    def invalid(method, path, token, **kwargs):
        if path.endswith("get_hunt_import_batch_items"):
            return {"available": True, "items": [{"candidate_id": candidate, "created": "true"}]}
        return original(method, path, token, **kwargs)
    cloud.side_effect = invalid
    assert client.get(url).status_code == 502


def test_recoverable_import_uses_scoped_rpcs_and_checks_responses(api):
    _, client, cloud = api
    original = cloud.side_effect
    item = {"source_url":"https://www.linkedin.com/in/fictional/", "source_title":"Fictional"}
    batch = {"request_id": REQUEST, "created_at":"2026-12-25T00:00:00Z", "items":[{**item, "ordinal":1, "status":"pending", "candidate_id":None, "attempt":0, "error_code":None}]}
    def reply(method, path, token, **kwargs):
        if path.endswith("start_hunt_recovery"): return batch
        if path.endswith("process_hunt_recovery_item"):
            return {**batch, "items":[{**batch["items"][0], "status":"successful", "candidate_id":"10000000-0000-4000-8000-000000000020", "attempt":1}]}
        if path.endswith("list_hunt_recovery"): return {"batches":[batch],"has_more":False}
        return original(method, path, token, **kwargs)
    cloud.side_effect = reply
    assert client.post(ROOT+"/recovery",json={"request_id":REQUEST,"items":[item]}).status_code == 200
    assert client.get(ROOT+"/recovery").json()["batches"][0]["items"][0]["status"] == "pending"
    assert client.post(ROOT+f"/recovery/{REQUEST}/items/1",json={"expected_attempt":0,"operation_id":REQUEST}).status_code == 200
    assert client.post(ROOT+f"/recovery/{REQUEST}/items/51",json={"expected_attempt":0,"operation_id":REQUEST}).status_code == 422
    batch["items"][0]["status"] = "successful"
    assert client.get(ROOT+"/recovery").status_code == 502


def test_recovery_respects_gate_scope_and_body_limit(api, monkeypatch):
    module, client, cloud = api
    monkeypatch.setattr(module, "isolated_import_enabled", lambda *args: False)
    assert client.get(ROOT+"/recovery").status_code == 503
    assert client.post(ROOT+f"/recovery/{REQUEST}/items/1",json={"expected_attempt":0,"operation_id":REQUEST}).status_code == 503
    monkeypatch.setattr(module, "isolated_import_enabled", lambda *args: True)
    role = {"id": JOB, "client_id": CLIENT, "owner_id": str(uuid4()), "status": "Active"}
    cloud.side_effect = lambda *args, **kwargs: [role]
    assert client.get(ROOT+"/recovery").status_code == 404
    assert client.post(ROOT+f"/recovery/{REQUEST}/items/1",content=b"x" * 4097,headers={"content-type":"application/json"}).status_code == 413


def test_fifty_maximum_unicode_titles_can_be_previewed_and_committed(api):
    _, client, cloud = api
    data = ("source_url,source_title\n" + "".join(
        f"https://linkedin.com/in/fictional-{i},{'😀' * 200}\n" for i in range(50))).encode()
    preview = client.post(ROOT + "/preview?kind=csv", content=data, headers={"content-type": "application/octet-stream"})
    assert preview.status_code == 200 and len(preview.json()["items"]) == 50
    result = client.post(ROOT + "/commit", json={"request_id": REQUEST, "items": preview.json()["items"]})
    assert result.status_code == 200 and cloud.call_args.kwargs["json"]["p_items"] == preview.json()["items"]


def test_fail_closed_before_preview_and_reject_invalid_receipt(api, monkeypatch):
    module, client, cloud = api
    monkeypatch.setattr(module, "isolated_import_enabled", lambda *args: False)
    assert client.post(ROOT + "/preview?kind=csv", content=csv_rows(), headers={"content-type": "application/octet-stream"}).status_code == 503
    monkeypatch.setattr(module, "isolated_import_enabled", lambda *args: True)
    role = {"id": JOB, "client_id": CLIENT, "owner_id": str(uuid4()), "status": "Active"}
    cloud.side_effect = lambda method, path, token, **kwargs: [role]
    assert client.post(ROOT + "/preview?kind=csv", content=csv_rows(), headers={"content-type": "application/octet-stream"}).status_code == 404
    cloud.side_effect = lambda method, path, token, **kwargs: {"request_id": str(uuid4()), "created": 50, "duplicates": 0} if path.endswith("import_hunt_candidates") else [{**role, "owner_id": OWNER}]
    assert client.post(ROOT + "/commit", json={"request_id": REQUEST, "items": preview_hunt_import(csv_rows(), "csv")}).status_code == 502


@pytest.mark.parametrize("denied_status", [404, 503])
def test_database_gate_and_role_denial_apply_before_file_parse(api, monkeypatch, denied_status):
    module, client, cloud = api
    role = {"id": JOB, "client_id": CLIENT, "owner_id": OWNER, "status": "Active"}
    def deny_gate(method, path, token, **kwargs):
        if path.endswith("list_hunt_import_history"):
            raise module.HTTPException(denied_status, "Import unavailable.")
        return [role]
    cloud.side_effect = deny_gate
    parser = Mock(side_effect=AssertionError("Parser must not run."))
    monkeypatch.setattr(module, "preview_hunt_import", parser)
    assert client.post(ROOT + "/preview?kind=csv", content=csv_rows(), headers={"content-type": "application/octet-stream"}).status_code == denied_status
    parser.assert_not_called()
    cloud.side_effect = lambda method, path, token, **kwargs: {"events": []} if path.endswith("list_hunt_import_history") else [role]
    assert client.post(ROOT + "/preview?kind=csv", content=b"x" * (256 * 1024 + 1), headers={"content-type": "application/octet-stream"}).status_code == 413
    assert client.post(ROOT + "/commit", content=b"x" * 65537, headers={"content-type": "application/json"}).status_code == 413
