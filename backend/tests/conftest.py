"""Izolacja testów od lokalnej konfiguracji (backend/.env i zmienne powłoki).

Bez tego `app.main` wczytuje prywatny backend/.env dewelopera: prawdziwy klucz
SerpApi, REDIS_URL czy DATABASE_URL zmieniają zachowanie testów, a błędy mogą
wypisać sekrety w logu. Testy, które potrzebują danej zmiennej, ustawiają ją
same przez monkeypatch. Bazę testową wskazuje wyłącznie TRAVELCREW_TEST_DATABASE.
"""
import os

import dotenv
import pytest

# Musi zadziałać przed pierwszym importem `app`, który wywołuje load_dotenv().
dotenv.load_dotenv = lambda *args, **kwargs: False

CONFIG_VARS = (
    "AI_PROVIDER", "OPENAI_API_KEY", "OPENAI_MODEL", "GEMINI_API_KEY", "GEMINI_MODEL", "OLLAMA_MODEL",
    "DATABASE_URL", "REDIS_URL", "APP_ORIGIN",
    "SERPAPI_API_KEY", "SERPAPI_WORKFLOW_MAX", "SERPAPI_EXTRA_SEARCH",
    "OVERPASS_URL", "OSRM_FOOT_URL", "OSRM_DRIVING_URL",
    "OPTIMIZER_PRICE_WEIGHT", "OPTIMIZER_COMFORT_WEIGHT",
)

for name in CONFIG_VARS:
    os.environ.pop(name, None)


@pytest.fixture(autouse=True)
def isolated_config(monkeypatch):
    for name in CONFIG_VARS:
        monkeypatch.delenv(name, raising=False)
