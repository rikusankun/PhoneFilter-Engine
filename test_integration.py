"""
Integration tests for the PhoneFilter-Engine API.
"""
import pytest
from fastapi.testclient import TestClient
import sys
sys.path.insert(0, "D:/开发项目/PhoneFilter-Engine")
from server import app

client = TestClient(app)


class TestHealthEndpoints:
    def test_stats_endpoint(self):
        response = client.get("/stats?refresh=true")
        assert response.status_code == 200
        data = response.json()
        assert "total_records" in data
        assert "pool" in data
        assert "gender" in data
        assert "age" in data

    def test_lookup_endpoint(self):
        response = client.get("/lookup?profile=all")
        assert response.status_code == 200
        data = response.json()
        assert "total" in data
        assert "rows" in data
        assert "profile" in data


class TestExportEndpoints:
    def test_export_endpoint(self):
        response = client.get("/export?user_id=test&profile=all&limit=10")
        assert response.status_code == 200
        assert response.headers["content-type"] == "text/csv; charset=utf-8"
        assert "Content-Disposition" in response.headers

    def test_export_by_state(self):
        response = client.get("/export/by-state?user_id=test&state=CA&profile=all&limit=10")
        assert response.status_code == 200
        assert response.headers["content-type"] == "text/csv; charset=utf-8"
        assert "Content-Disposition" in response.headers


class TestScoringEndpoints:
    def test_scoring_weights(self):
        response = client.get("/scoring/weights")
        assert response.status_code == 200
        data = response.json()
        assert "weights" in data
        assert "total" in data

    def test_scoring_history(self):
        response = client.get("/scoring/history?phone=12012020000")
        assert response.status_code == 200
        data = response.json()
        assert "phone" in data
        assert "history" in data


class TestImportEndpoints:
    def test_import_preview(self):
        # This would need a test file, skipping for now
        pass


class TestAdminEndpoints:
    def test_dedup_status(self):
        response = client.get("/admin/dedup/status")
        assert response.status_code == 200
        data = response.json()
        assert "tables" in data


if __name__ == "__main__":
    pytest.main([__file__, "-v"])