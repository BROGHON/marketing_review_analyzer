import pytest

from app.config import get_settings
from app.services import database


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(database, "ROOT_DIR", tmp_path / "fallback")
    monkeypatch.setenv("MRA_DATABASE_URL", f"sqlite:///{tmp_path / 'configured.db'}")
    monkeypatch.setenv("MRA_LLM_PROVIDER", "mock")
    monkeypatch.setenv("MRA_ENVIRONMENT", "development")
    monkeypatch.delenv("MRA_API_KEY", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
