# ✈️ TravelCrew AI

**Multi-Agent Travel Planning & Optimization System**

TravelCrew AI to aplikacja webowa wspomagająca planowanie podróży. Łączy wyszukiwanie rzeczywistych ofert lotniczych i noclegowych z analizą budżetu, planowaniem atrakcji oraz porównywaniem alternatywnych wariantów wyjazdu.

Projekt rozwijany jest przez pięcioosobowy zespół. Wykorzystuje **React + TypeScript**, **Python + FastAPI**, **LangGraph**, **PostgreSQL/PostGIS**, **Redis** i zewnętrzne źródła danych podróżniczych.

> **Status:** projekt akademicki w trakcie rozwoju (MVP). Ceny i dostępność ofert należy potwierdzić u sprzedawcy przed rezerwacją. Aplikacja nie realizuje płatności ani rezerwacji.

## ✨ Funkcjonalności

- **Wyszukiwanie lotów** — połączenia w obie strony, informacje o cenach, godzinach i przesiadkach oraz opcje przejścia do sprzedawcy, jeśli są dostępne.
- **Elastyczne terminy podróży** — kalendarz cen dla wybranego miesiąca i długości pobytu, pozwalający znaleźć korzystniejsze daty.
- **Wyszukiwanie hoteli** — zestawianie propozycji zakwaterowania i dostępnych ofert sprzedawców.
- **Porównanie wariantów podróży** — profile *ekonomiczny*, *zrównoważony* i *komfortowy*, oceniane według kosztu, wygody i dostępnych danych.
- **Plan dzień po dniu** — proponowane atrakcje, gastronomia, przejazdy i wydarzenia, z uwzględnieniem wybranych preferencji.
- **Kontrola budżetu** — oddzielne prezentowanie cen pochodzących ze źródeł, szacunków i kosztów nieznanych.
- **Konta i zapisane podróże** — zapisywanie wyjazdów, historia wersji i ponowna weryfikacja wybranych ofert.
- **Przepływ wieloagentowy** — komponenty współpracujące przy doborze miejsc, planowaniu, optymalizacji i kontroli spójności.

**Uwaga:** gdy dostępna jest tylko jedna sensowna kombinacja lotu i hotelu, kilka wariantów może wykorzystywać te same oferty. System nie powinien tworzyć sztucznych różnic ani wymyślać cen.

## 🧰 Technologie

| Warstwa | Technologie |
| --- | --- |
| Frontend | React, TypeScript, Vite, CSS |
| Backend | Python, FastAPI, Pydantic, HTTPX |
| Logika agentowa | LangGraph; konfigurowalne modele językowe w przepływie Coordinator / Planner |
| Baza danych | PostgreSQL 17, PostGIS |
| Cache i dane tymczasowe | Redis 7 |
| Integracja ofert | SerpApi — Google Flights, Flights Calendar, Google Hotels |
| Dane lokalne | OpenStreetMap / Overpass, Open-Meteo, OSRM i źródła wydarzeń |
| Infrastruktura | Docker Compose, Git |
| Testy | pytest, TypeScript, build Vite |

Nie każdy element nazwany „agentem” wykonuje zapytanie do LLM: część zadań, w szczególności ranking, obliczenia kosztów i walidacja, jest realizowana algorytmicznie. Pozwala to ograniczać koszty i poprawiać przewidywalność wyników.

## 🧩 Architektura

```text
                  React + TypeScript (Vite)
                             |
                       FastAPI (Python)
                             |
            +----------------+------------------+
            |                |                  |
        LangGraph        SerpApi API       Konta / podróże
            |                |                  |
       Planowanie       Loty i hotele       PostgreSQL
       i ranking         Kalendarz cen       + PostGIS
            |
     OSM / Pogoda / Routing / Wydarzenia

            Redis — cache, sesje wyszukiwania,
                    limity i dane tymczasowe
```

Najważniejsze moduły znajdują się w `backend/app/` (API, grafy, ranking, planowanie, konta i zapisane podróże) oraz `frontend/src/` (formularze, eksplorator lotów, porównywarka, budżet i harmonogram).

## 🚀 Uruchomienie lokalnie (Windows)

### Wymagania

- Python **3.12 lub 3.13**
- Node.js (aktualna wersja LTS) i npm
- Docker Desktop z działającym silnikiem Linux / WSL 2
- Klucz **SerpApi** do wyszukiwania lotów i hoteli
- Opcjonalnie: klucz API modelu językowego (OpenAI lub Gemini) albo lokalny Ollama do przepływu tekstowego Coordinator / Planner

### 1. Sklonuj repozytorium

```cmd
git clone https://github.com/TWOJ_LOGIN/TravelCrewAI.git
cd TravelCrewAI
```

Zastąp `TWOJ_LOGIN` nazwą właściciela repozytorium.

### 2. Uruchom bazę danych i Redis

```cmd
docker compose up -d
docker compose ps
```

Lokalne porty: PostgreSQL `127.0.0.1:5433`, Redis `127.0.0.1:6379`.

### 3. Skonfiguruj backend

W **CMD**:

```cmd
copy backend\.env.example backend\.env
cd backend
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Jeżeli korzystasz z Pythona 3.12, zmień `-3.13` na `-3.12`.

W pliku `backend/.env` ustaw przynajmniej `DATABASE_URL` i `SERPAPI_API_KEY`. Jeśli chcesz korzystać z tekstowego Coordinator/Planner, skonfiguruj także wybranego dostawcę LLM.

```dotenv
DATABASE_URL=postgresql://travelcrew:travelcrew_dev_password@127.0.0.1:5433/travelcrew
REDIS_URL=redis://127.0.0.1:6379/0
SERPAPI_API_KEY=TU_WSTAW_KLUCZ
AI_PROVIDER=openai
OPENAI_API_KEY=
```

To wyłącznie przykład konfiguracji developerskiej. Współdzielone środowiska wymagają własnych, silnych haseł i oddzielnych sekretów.

Uruchom migracje oraz API:

```cmd
.venv\Scripts\python.exe -m app.migrate
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

### 4. Uruchom frontend

W **drugim terminalu** (z katalogu głównego projektu):

```cmd
cd frontend
npm ci
npm run dev
```

- **Aplikacja:** http://127.0.0.1:5173
- **Dokumentacja API:** http://127.0.0.1:8000/docs
- **Status backendu:** http://127.0.0.1:8000/api/health
- **Status bazy:** http://127.0.0.1:8000/api/health/db

Serwer Vite przekazuje żądania `/api` do backendu FastAPI.

## 🔐 Konfiguracja i bezpieczeństwo

| Zmienna | Opis |
| --- | --- |
| `SERPAPI_API_KEY` | Klucz do wyszukiwania ofert przez SerpApi |
| `DATABASE_URL` | Połączenie z PostgreSQL |
| `REDIS_URL` | Redis dla cache i danych tymczasowych |
| `AI_PROVIDER` | Dostawca LLM: `openai`, `gemini` lub `ollama` |
| `OPENAI_API_KEY` / `GEMINI_API_KEY` | Klucz wybranego modelu chmurowego |
| `SERPAPI_WORKFLOW_MAX` | Limit żądań dostawcy na jedno planowanie |
| `SERPAPI_EXTRA_SEARCH` | Włączenie/wyłączenie dodatkowych wyszukiwań miejsc i wydarzeń |
| `APP_ORIGIN` | Zaufany adres frontendu |

- **Nigdy nie commituj plików `.env`**, kluczy API, haseł, `.venv` ani `node_modules`.
- Każdy członek zespołu powinien korzystać z własnej lokalnej konfiguracji.
- Zapytania do płatnych API są limitowane i buforowane, ale rzeczywiste zużycie zależy od wybranej usługi i abonamentu.
- Przed udostępnieniem aplikacji publicznie należy uzupełnić konfigurację bezpieczeństwa i przygotować oddzielne środowisko produkcyjne.

## 🧪 Testowanie

Backend (w katalogu `backend`):

```cmd
.venv\Scripts\python.exe -m compileall -q app tests
.venv\Scripts\python.exe -m pytest -q
```

Testy dostawców wykorzystują dane symulowane. Testy integracyjne wymagające PostgreSQL korzystają z **oddzielnej bazy testowej** wskazanej przez `TRAVELCREW_TEST_DATABASE`; bez niej część testów może zostać pominięta. Nie ustawiaj jej na swojej bazie developerskiej.

Frontend (w katalogu `frontend`):

```cmd
npm run build
```

## 📂 Struktura projektu

```text
TravelCrewAI/
├── backend/
│   ├── app/                 # API, logika agentowa i biznesowa
│   │   ├── providers/       # Integracje z zewnętrznymi usługami
│   │   ├── planning.py      # Planowanie i porównanie podróży
│   │   ├── ranking.py       # Ocena wariantów
│   │   ├── flights.py       # Wyszukiwanie lotów i hoteli
│   │   └── trips.py         # Zapis, wersjonowanie i odświeżanie
│   ├── tests/               # Testy backendu
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   └── src/                 # React, formularze i widoki wyników
├── infra/                   # Schemat i migracje SQL
├── docker-compose.yml
└── README.md
```

## ⚠️ Ograniczenia

- Ceny i dostępność lotów/hoteli pochodzą z zewnętrznych wyników wyszukiwania; mogą się zmieniać. Link rezerwacyjny nie zawsze jest dostępny.
- Dostępność atrakcji, godziny otwarcia, wydarzenia i rzeczywiste czasy transportu mogą wymagać dodatkowego potwierdzenia.
- Szacowane koszty nie są równoznaczne z potwierdzonymi ofertami.
- Projekt nie obsługuje dokonywania rezerwacji ani płatności wewnątrz aplikacji.

## 👥 Zespół

Projekt realizowany zespołowo przez **5 osób** w ramach zajęć akademickich. Podział zadań, dokumentację techniczną oraz kolejne etapy rozwoju będziemy uzupełniać wraz z postępem projektu.
