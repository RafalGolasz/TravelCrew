#!/usr/bin/env python3
"""Wieloplatformowe uruchamianie TravelCrew AI (Windows, macOS, Linux).

Użycie (z katalogu głównego projektu):
    macOS / Linux:  python3 dev.py <polecenie>
    Windows:        py dev.py <polecenie>

Polecenia:
    setup     tworzy backend/.env, backend/.venv, instaluje zależności backendu i frontendu
    db        uruchamia PostgreSQL i Redis (docker compose up -d)
    migrate   wykonuje migracje bazy
    backend   uruchamia API FastAPI (http://127.0.0.1:8000)
    frontend  uruchamia serwer Vite (http://127.0.0.1:5173)
    start     db + migrate + backend + frontend w jednym terminalu (Ctrl+C zatrzymuje)
    test      testy backendu i build frontendu
    stop      zatrzymuje kontenery bazy i Redisa (docker compose stop)

Skrypt korzysta wyłącznie z biblioteki standardowej, więc działa przed instalacją zależności.
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
VENV = BACKEND / ".venv"
WINDOWS = os.name == "nt"
SUPPORTED = ((3, 13), (3, 12))  # kolejność preferencji


def info(message: str) -> None:
    print(f"\033[1;36m==>\033[0m {message}", flush=True)


def fail(message: str) -> None:
    raise SystemExit(f"\033[1;31mBłąd:\033[0m {message}")


def tool(name: str) -> str:
    # shutil.which znajduje także npm.cmd / docker.exe na Windowsie.
    path = shutil.which(name)
    if not path:
        hints = {
            "npm": "Zainstaluj Node.js LTS: https://nodejs.org (macOS: brew install node).",
            "docker": "Zainstaluj i uruchom Docker Desktop: https://www.docker.com/products/docker-desktop/.",
        }
        fail(f"Nie znaleziono programu „{name}”. {hints.get(name, '')}")
    return path


def run(cmd: list[str], cwd: Path = ROOT) -> None:
    print("   $ " + " ".join(str(part) for part in cmd), flush=True)
    result = subprocess.run(cmd, cwd=cwd)
    if result.returncode != 0:
        fail(f"Polecenie zakończyło się kodem {result.returncode}.")


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")


def require_venv() -> str:
    python = venv_python()
    if not python.exists():
        fail("Brak backend/.venv. Najpierw uruchom: " + ("py dev.py setup" if WINDOWS else "python3 dev.py setup"))
    return str(python)


def version_of(cmd: list[str]) -> tuple[int, int] | None:
    try:
        out = subprocess.run([*cmd, "-c", "import sys; print(*sys.version_info[:2])"],
                             capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    major, minor = out.stdout.split()
    return int(major), int(minor)


def find_base_python() -> list[str]:
    """Interpreter 3.12/3.13 do stworzenia venv; bieżący, jeśli pasuje."""
    if sys.version_info[:2] in SUPPORTED:
        return [sys.executable]
    candidates: list[list[str]] = []
    for major, minor in SUPPORTED:
        if WINDOWS:
            candidates.append(["py", f"-{major}.{minor}"])
        else:
            candidates.append([f"python{major}.{minor}"])
    for cmd in candidates:
        if (WINDOWS or shutil.which(cmd[0])) and version_of(cmd) in SUPPORTED:
            return cmd
    install = ("winget install Python.Python.3.13" if WINDOWS else "brew install python@3.13")
    fail(f"Potrzebny jest Python 3.12 lub 3.13 (bieżący: {sys.version.split()[0]}). Zainstaluj go, np.: {install}")
    return []


def setup(_args) -> None:
    env, example = BACKEND / ".env", BACKEND / ".env.example"
    if env.exists():
        info("backend/.env już istnieje, pozostawiam bez zmian.")
    else:
        shutil.copyfile(example, env)
        info("Utworzono backend/.env z .env.example. Uzupełnij w nim SERPAPI_API_KEY i klucz LLM.")

    python = venv_python()
    if python.exists() and version_of([str(python)]) not in SUPPORTED:
        info("Istniejące backend/.venv ma nieobsługiwaną wersję Pythona, tworzę je od nowa.")
        shutil.rmtree(VENV)
    if not python.exists():
        base = find_base_python()
        info(f"Tworzę backend/.venv ({' '.join(base)})")
        run([*base, "-m", "venv", str(VENV)])

    info("Instaluję zależności backendu")
    run([str(python), "-m", "pip", "install", "--upgrade", "pip"])
    run([str(python), "-m", "pip", "install", "-r", "requirements.txt"], cwd=BACKEND)

    info("Instaluję zależności frontendu")
    run([tool("npm"), "ci"], cwd=FRONTEND)
    info("Gotowe. Dalej: " + ("py dev.py start" if WINDOWS else "python3 dev.py start"))


def compose(*args: str) -> None:
    run([tool("docker"), "compose", *args])


def db(_args) -> None:
    info("Uruchamiam PostgreSQL i Redis")
    compose("up", "-d", "--wait")


def stop(_args) -> None:
    compose("stop")


def migrate(_args) -> None:
    info("Migracje bazy")
    run([require_venv(), "-m", "app.migrate"], cwd=BACKEND)


def backend_cmd() -> list[str]:
    return [require_venv(), "-m", "uvicorn", "app.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000"]


def frontend_cmd() -> list[str]:
    if not (FRONTEND / "node_modules").exists():
        fail("Brak frontend/node_modules. Najpierw uruchom setup.")
    return [tool("npm"), "run", "dev"]


def backend(_args) -> None:
    run(backend_cmd(), cwd=BACKEND)


def frontend(_args) -> None:
    run(frontend_cmd(), cwd=FRONTEND)


def start(args) -> None:
    if not args.no_db:
        db(args)
        migrate(args)
    def interrupt(*_):
        raise KeyboardInterrupt

    # Zamknięcie terminala / kill traktujemy jak Ctrl+C, żeby nie zostawić serwerów w tle.
    signal.signal(signal.SIGTERM, interrupt)
    if hasattr(signal, "SIGBREAK"):  # Ctrl+Break na Windowsie
        signal.signal(signal.SIGBREAK, interrupt)
    processes = [
        subprocess.Popen(backend_cmd(), cwd=BACKEND),
        subprocess.Popen(frontend_cmd(), cwd=FRONTEND),
    ]
    info("Aplikacja: http://127.0.0.1:5173   API: http://127.0.0.1:8000/docs   (Ctrl+C kończy)")
    try:
        while all(p.poll() is None for p in processes):
            time.sleep(0.5)
        info("Jeden z procesów zakończył działanie, zatrzymuję pozostałe.")
    except KeyboardInterrupt:
        info("Zatrzymuję serwery")
    finally:
        for p in processes:
            if p.poll() is None:
                p.terminate()
        for p in processes:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()


def test(_args) -> None:
    python = require_venv()
    info("Testy backendu")
    run([python, "-m", "compileall", "-q", "app", "tests"], cwd=BACKEND)
    run([python, "-m", "pytest", "-q"], cwd=BACKEND)
    info("Build frontendu")
    run([tool("npm"), "run", "build"], cwd=FRONTEND)


def main() -> None:
    if WINDOWS:
        os.system("")  # włącza kolory ANSI w konsoli Windows
    parser = argparse.ArgumentParser(description="Uruchamianie TravelCrew AI na Windows, macOS i Linux.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, handler, help_text in (
        ("setup", setup, "instalacja: .env, venv, zależności backendu i frontendu"),
        ("db", db, "uruchom PostgreSQL i Redis w Dockerze"),
        ("migrate", migrate, "wykonaj migracje bazy"),
        ("backend", backend, "uruchom API (port 8000)"),
        ("frontend", frontend, "uruchom frontend (port 5173)"),
        ("start", start, "baza + migracje + backend + frontend"),
        ("test", test, "testy backendu i build frontendu"),
        ("stop", stop, "zatrzymaj kontenery bazy i Redisa"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.set_defaults(handler=handler)
        if name == "start":
            command.add_argument("--no-db", action="store_true", help="pomiń docker compose i migracje")
    args = parser.parse_args()
    args.handler(args)


if __name__ == "__main__":
    main()
