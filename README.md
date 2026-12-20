# ✈️ TravelCrew AI

**Multi-Agent Travel Planning & Optimization System**

TravelCrew AI to aplikacja webowa wspomagająca planowanie podróży. Łączy wyszukiwanie rzeczywistych ofert lotniczych i noclegowych z analizą budżetu, planowaniem atrakcji oraz porównywaniem alternatywnych wariantów wyjazdu.

Projekt rozwijany jest przez pięcioosobowy zespół. Wykorzystuje **React + TypeScript**, **Python + FastAPI**, **LangGraph**, **PostgreSQL/PostGIS**, **Redis** i zewnętrzne źródła danych podróżniczych.

> **Status:** projekt akademicki w trakcie rozwoju (MVP). Ceny i dostępność ofert należy potwierdzić u sprzedawcy przed rezerwacją. Aplikacja nie realizuje płatności ani rezerwacji.

## ✨ Funkcjonalności

- **Wyszukiwanie lotów** — połączenia w obie strony, informacje o cenach, godzinach i przesiadkach oraz opcje przejścia do sprzedawcy, jeśli są dostępne.
- **Dojazd samochodem lub pociągiem** — zamiast lotu można wybrać samochód (trasa z OpenStreetMap/OSRM, szacowany koszt paliwa dla całej grupy oraz winiety w krajach na trasie: Austria, Czechy, Słowacja, Słowenia, Bułgaria według cen operatorów, a dla Węgier, Szwajcarii i Rumunii informacja, że winieta jest wymagana; płatne odcinki autostrad, np. A4 Katowice–Kraków, są sygnalizowane bez wyceny) albo pociąg (rozkład z Google Maps przez SerpApi). Google nie podaje cen biletów kolejowych, więc cenę można wpisać jako szacunek; w budżecie jest ona oznaczona jako szacunek, a nie cena ze źródła.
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
| Integracja ofert | SerpApi — Google Flights, Flights Calendar, Google Hotels, Google Maps Directions (pociągi) |
| Dane lokalne | OpenStreetMap / Overpass, Open-Meteo, OSRM, źródła wydarzeń, granice państw Natural Earth (domena publiczna), kursy walut NBP |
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

## 🚀 Uruchomienie lokalnie (Windows i macOS)

Projekt uruchamia się tak samo na **Windows** i **macOS** (a także Linux) za pomocą skryptu [`dev.py`](dev.py) w katalogu głównym. Skrypt korzysta tylko z biblioteki standardowej Pythona i sam dobiera ścieżki właściwe dla systemu (`.venv\Scripts` na Windows, `.venv/bin` na macOS).

Jedyna różnica między systemami to sposób wywołania Pythona:

| System | Polecenie |
| --- | --- |
| Windows (CMD / PowerShell) | `py dev.py <polecenie>` |
| macOS / Linux (Terminal) | `python3 dev.py <polecenie>` |

### Wymagania

- Python **3.12 lub 3.13**
  - Windows: [python.org](https://www.python.org/downloads/) lub `winget install Python.Python.3.13`
  - macOS: `brew install python@3.13`
  - Jeśli domyślny `python3` / `py` ma inną wersję, nic nie szkodzi: `dev.py` sam znajdzie `python3.13` / `python3.12` (macOS) lub `py -3.13` / `py -3.12` (Windows) i użyje go do utworzenia środowiska.
- Node.js (aktualna wersja LTS) i npm — Windows: [nodejs.org](https://nodejs.org), macOS: `brew install node`
- Docker Desktop (Windows: silnik Linux / WSL 2; macOS: Apple Silicon lub Intel)
- Klucz **SerpApi** do wyszukiwania lotów i hoteli
- Opcjonalnie: klucz API modelu językowego (OpenAI lub Gemini) albo lokalny Ollama do przepływu tekstowego Coordinator / Planner

### 1. Sklonuj repozytorium

```bash
git clone https://github.com/TWOJ_LOGIN/TravelCrewAI.git
cd TravelCrewAI
```

Zastąp `TWOJ_LOGIN` nazwą właściciela repozytorium.

### 2. Instalacja (jednorazowo)

Windows:

```cmd
py dev.py setup
```

macOS:

```bash
python3 dev.py setup
```

Polecenie `setup`:

- kopiuje `backend/.env.example` do `backend/.env` (jeśli plik jeszcze nie istnieje),
- tworzy `backend/.venv` z Pythonem 3.12/3.13 i instaluje `backend/requirements.txt`,
- instaluje zależności frontendu (`npm ci`).

Następnie w pliku `backend/.env` ustaw przynajmniej `DATABASE_URL` i `SERPAPI_API_KEY`. Jeśli chcesz korzystać z tekstowego Coordinator/Planner, skonfiguruj także wybranego dostawcę LLM.

```dotenv
DATABASE_URL=postgresql://travelcrew:travelcrew_dev_password@127.0.0.1:5433/travelcrew
REDIS_URL=redis://127.0.0.1:6379/0
SERPAPI_API_KEY=TU_WSTAW_KLUCZ
AI_PROVIDER=openai
OPENAI_API_KEY=
```

To wyłącznie przykład konfiguracji developerskiej. Współdzielone środowiska wymagają własnych, silnych haseł i oddzielnych sekretów.

### 3. Uruchomienie

Upewnij się, że Docker Desktop działa, a potem:

Windows:

```cmd
py dev.py start
```

macOS:

```bash
python3 dev.py start
```

`start` uruchamia PostgreSQL i Redis (`docker compose up -d`), wykonuje migracje, a następnie w jednym terminalu startuje backend FastAPI i frontend Vite. **Ctrl+C** zatrzymuje oba serwery (kontenery działają dalej; zatrzymasz je przez `dev.py stop`).

- **Aplikacja:** http://127.0.0.1:5173
- **Dokumentacja API:** http://127.0.0.1:8000/docs
- **Status backendu:** http://127.0.0.1:8000/api/health
- **Status bazy:** http://127.0.0.1:8000/api/health/db

Lokalne porty: PostgreSQL `127.0.0.1:5433`, Redis `127.0.0.1:6379`. Serwer Vite przekazuje żądania `/api` do backendu FastAPI.

### Pozostałe polecenia `dev.py`

| Polecenie | Działanie |
| --- | --- |
| `setup` | `.env`, `backend/.venv`, zależności backendu i frontendu |
| `start` | baza + migracje + backend + frontend (`start --no-db` pomija Dockera i migracje) |
| `db` | tylko PostgreSQL i Redis w Dockerze |
| `migrate` | tylko migracje bazy |
| `backend` | tylko API FastAPI z przeładowaniem (port 8000) |
| `frontend` | tylko serwer Vite (port 5173) |
| `test` | testy backendu i build frontendu |
| `stop` | zatrzymuje kontenery bazy i Redisa |

Backend i frontend można też uruchomić w dwóch osobnych terminalach: `dev.py backend` oraz `dev.py frontend`.

<details>
<summary>Uruchomienie ręczne, bez <code>dev.py</code></summary>

| Krok | Windows (CMD) | macOS (Terminal) |
| --- | --- | --- |
| Baza i Redis | `docker compose up -d` | `docker compose up -d` |
| Plik `.env` | `copy backend\.env.example backend\.env` | `cp backend/.env.example backend/.env` |
| Środowisko | `cd backend` → `py -3.13 -m venv .venv` | `cd backend` → `python3.13 -m venv .venv` |
| Zależności | `.venv\Scripts\python.exe -m pip install -r requirements.txt` | `.venv/bin/python -m pip install -r requirements.txt` |
| Migracje | `.venv\Scripts\python.exe -m app.migrate` | `.venv/bin/python -m app.migrate` |
| API | `.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000` | `.venv/bin/python -m uvicorn app.main:app --reload --port 8000` |
| Frontend (drugi terminal, z katalogu głównego) | `cd frontend` → `npm ci` → `npm run dev` | `cd frontend` → `npm ci` → `npm run dev` |

</details>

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

Windows: `py dev.py test` · macOS: `python3 dev.py test`

Polecenie wykonuje `compileall` i `pytest` w katalogu `backend`, a następnie `npm run build` we frontendzie. Ręcznie (w katalogu `backend`): `.venv\Scripts\python.exe -m pytest -q` (Windows) lub `.venv/bin/python -m pytest -q` (macOS).

Testy dostawców wykorzystują dane symulowane. Testy integracyjne wymagające PostgreSQL korzystają z **oddzielnej bazy testowej** wskazanej przez `TRAVELCREW_TEST_DATABASE`; bez niej część testów może zostać pominięta. Nie ustawiaj jej na swojej bazie developerskiej.

## 📂 Struktura projektu

```text
TravelCrewAI/
├── backend/
│   ├── app/                 # API, logika agentowa i biznesowa
│   │   ├── providers/       # Integracje z zewnętrznymi usługami
│   │   ├── planning.py      # Planowanie i porównanie podróży
│   │   ├── ranking.py       # Ocena wariantów
│   │   ├── flights.py       # Wyszukiwanie lotów i hoteli
│   │   ├── ground.py        # Dojazd samochodem i pociągiem
│   │   ├── tolls.py         # Winiety i płatne odcinki (ceny do aktualizacji co rok)
│   │   └── trips.py         # Zapis, wersjonowanie i odświeżanie
│   ├── tests/               # Testy backendu
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   └── src/                 # React, formularze i widoki wyników
├── infra/                   # Schemat i migracje SQL
├── dev.py                   # Uruchamianie na Windows i macOS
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
