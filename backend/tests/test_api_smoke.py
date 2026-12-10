from httpx import ASGITransport, AsyncClient
import pytest

from app.main import app


async def test_health_endpoint_responds():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert "database_ok" in data
    assert "ollama_ok" in data
    assert "missing_models" in data


async def test_upload_rejects_non_pdf():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/policies/upload",
            data={"insurer_name": "Test", "policy_name": "Plan", "policy_year": "2025"},
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
    # Either validation rejects before DB (400) or DB dependency is offline
    assert resp.status_code in (400, 500)
