# System monitorowania cen i powiadomień e-commerce

[![Version 1.1.0](https://img.shields.io/badge/Version-1.1.0-6366F1)](https://github.com/KesLid/price-monitor)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-REST%20API-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![Live Demo](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages-10B981)](https://keslid.github.io/price-monitor/)

> **Live Demo (bez serwera, działa od razu w przeglądarce):** **[https://keslid.github.io/price-monitor/](https://keslid.github.io/price-monitor/)**
> **Repozytorium GitHub:** [https://github.com/KesLid/price-monitor](https://github.com/KesLid/price-monitor)

Automatyczny system monitorowania cen w sklepach internetowych z analizą historii zmian, wykrywaniem okazji poniżej progu docelowego oraz wielokanałowymi powiadomieniami. Projekt został przygotowany w architekturze kontenerowej (**Python, FastAPI, PostgreSQL, APScheduler, Docker**) z naciskiem na bezpieczeństwo (brak ekspozycji w sieci zewnętrznej) oraz **statyczne Live Demo działające bez serwera**.

---

## Kluczowe funkcjonalności

- **Cykliczny harmonogram (APScheduler):** osobny kontener `scheduler` automatycznie sprawdza ceny aktywnych produktów co `CHECK_INTERVAL_MINUTES` minut (z obsługą bezpiecznego zatrzymania `SIGTERM`/`SIGINT` oraz trybu jednorazowego `--once`).
- **Wielopoziomowy scraper HTML (`httpx` + `BeautifulSoup4` + `lxml`):**
  - obsługa niestandardowego selektora CSS, danych strukturalnych **JSON-LD (`schema.org/Product`)**, meta tagów (`product:price:amount`, `itemprop="price"`) oraz popularnych wzorców e-commerce,
  - parser polskich i międzynarodowych formatów cen (np. `1 299,99 zł`, `2499.00 PLN`, `€ 89,50`, `1.299,00 zł`),
  - wbudowany tryb bezpiecznej symulacji `mock://` do testów bez odpytywania zewnętrznych sklepów.
- **Historia cen w PostgreSQL (SQLAlchemy 2.0):** zapisywanie wszystkich pomiarów, automatyczne wyznaczanie ceny minimalnej, maksymalnej, średniej i **mediany**, pełna relacja `Product -> PriceHistory` oraz `Product -> NotificationLog`.
- **Analityka cenowa, Deal Score (0–100) i rekomendacje zakupu (v1.1):** automatyczna ocena atrakcyjności oferty (bliskość historycznego minimum, próg alertu, odchylenie od średniej), wykrywanie trendu (`Spada` / `Rośnie` / `Stabilny`), polska rekomendacja zakupu oraz widget **Porównanie sklepów** z filtrowaniem kliknięciem.
- **Kategorie produktów oraz eksport/import JSON (v1.1):** grupowanie i filtrowanie produktów po kategoriach (`Audio`, `Laptopy`, `Monitory`, `Smartwatche`, `Akcesoria`, `AGD`), wybór zakresu wykresu (`7D` / `14D` / `30D` / `Wszystko`) oraz przenośny **eksport/import listy produktów w JSON** z walidacją anty-SSRF i deduplikacją URL.
- **Powiadomienia z ochroną przed spamem (Cooldown):** wysyłka alertów po spadku ceny poniżej progu (`current_price <= target_price`) przez **E-mail (SMTP STARTTLS)**, **Discord Webhook**, **Telegram Bot API** lub bezpieczny tryb symulowany (`console`) z pełnym logowaniem w bazie danych.
- **Dashboard analityczny + REST API (FastAPI):** interaktywne wykresy historii cen (Chart.js), wskaźniki KPI, filtrowanie i sortowanie ofert (w tym po Deal Score), ręczne wyzwalanie sprawdzenia pojedynczego produktu lub całej listy oraz automatyczna dokumentacja OpenAPI (`/docs`).
- **Interaktywne Live Demo bez serwera (`docs/`):** w pełni funkcjonalny podgląd dashboardu (z pełnym zakresem funkcji v1.1 i prawdziwymi linkami do polskich sklepów) działający lokalnie z dysku (`file://`) lub na darmowym GitHub Pages — bez uruchamiania backendu.

---

## Architektura systemu

```mermaid
flowchart LR
    subgraph Docker["Siec wewnetrzna Docker (bridge)"]
        SCH["Scheduler (APScheduler)"] --> SCR["Scraper (httpx + BS4 + SSRF Guard)"]
        SCR --> DB[("PostgreSQL 16 (pgdata)")]
        SCR --> NOT["Notifier (Cooldown + SMTP / Discord / Telegram)"]
        NOT --> DB
        WEB["FastAPI Web + REST API (127.0.0.1:8000)"] <--> DB
        WEB --> SCR
    end

    USER["Uzytkownik lokalny (localhost)"] -->|"http://127.0.0.1:8000"| WEB
    EXT["Sklepy e-commerce (HTTPS / mock://)"] -.->|"Odczyt HTML / JSON-LD"| SCR
    NOT -.->|"Alerty"| CH["Email / Discord / Telegram"]

    DEMO["Statyczne Live Demo (docs/index.html)"] -->|"file:// lub GitHub Pages"| REC["Rekruter / Przegladarka (Zero serwera)"]
```

---

## Bezpieczeństwo (Security by Design)

Projekt został zaprojektowany tak, aby **nie wystawiać żadnych usług w sieci lokalnej ani w Internecie**:

1. **Wiązanie wyłącznie do `localhost` (`127.0.0.1:8000:8000`):** w pliku `docker-compose.yml` aplikacja `web` jest dostępna wyłącznie z tego samego komputera (`127.0.0.1`), nigdy na `0.0.0.0`.
2. **Brak ekspozycji bazy PostgreSQL:** kontener `db` komunikuje się wyłącznie wewnątrz odizolowanej sieci Docker bridge (`internal`) i nie otwiera żadnego portu na hoście.
3. **Ochrona przed SSRF (Server-Side Request Forgery):** walidator URL akceptuje wyłącznie schematy `http`, `https` oraz `mock`, blokując adresy prywatne, loopback (`127.0.0.1`, `localhost`, sieci RFC 1918) oraz niebezpieczne protokoły.
4. **Kontener nieuprzywilejowany (Non-Root):** obraz `Dockerfile` bazuje na lekkim `python:3.12-slim` i uruchamia aplikację jako dedykowany użytkownik systemowy `appuser` z opcjami `cap_drop: [ALL]` oraz `no-new-privileges:true`.
5. **Statyczne Live Demo bez serwera:** wersja demonstracyjna w katalogu `docs/` działa w 100% po stronie przeglądarki (`localStorage`) — brak backendu, brak otwartych portów i zerowa powierzchnia ataku.
6. **Brak sekretów w kodzie:** wszystkie hasła i tokeny są przekazywane wyłącznie przez plik `.env` (ignorowany przez `.gitignore`).

---

## Live Demo (3 sposoby uruchomienia)

Szczegółowa instrukcja krok po kroku znajduje się w pliku **[`LIVE_DEMO_GUIDE.md`](./LIVE_DEMO_GUIDE.md)**.

| Sposób | Wymaga serwera? | Czas uruchomienia | Zastosowanie |
| :--- | :---: | :---: | :--- |
| **1. Lokalny podgląd (`docs/index.html`)** | Nie | 2 sekundy | Natychmiastowe obejrzenie aplikacji przez otwarcie pliku w przeglądarce (`file://`) |
| **2. GitHub Pages (`main` -> `/docs`)** | Nie | Gotowe! | Publiczny link do CV i portfolio: [https://keslid.github.io/price-monitor/](https://keslid.github.io/price-monitor/) (bez serwera i bez ryzyka włamania) |
| **3. Chmura Full-Stack (Render / Railway)** | Tak (chmura) | ~5 minut | Opcjonalny pełny backend Python + PostgreSQL do prawdziwego monitorowania cen online |

---

## Szybki start (Docker Compose — tylko lokalnie)

### Wymagania
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (z Docker Compose v2)

### 1. Konfiguracja środowiska
```bash
cp .env.example .env
```
*(W Windows PowerShell: `Copy-Item .env.example .env`)*

Opcjonalnie uzupełnij dane SMTP, Discord lub Telegram w pliku `.env`. Bez ich konfiguracji powiadomienia działają w bezpiecznym trybie symulowanym i zapisują się w historii alertów.

### 2. Uruchomienie stosu (PostgreSQL + FastAPI + Scheduler)
```bash
docker compose up --build
```

### 3. Otwarcie aplikacji
Wejdź w przeglądarce na adres dostępny wyłącznie lokalnie:
- Dashboard: **`http://127.0.0.1:8000`**
- Dokumentacja OpenAPI (Swagger UI): **`http://127.0.0.1:8000/docs`**
- Healthcheck: **`http://127.0.0.1:8000/api/health`**

Aby załadować przykładowe polskie produkty (z kategoriami) i 30-dniową historię cen, kliknij przycisk zasilania danymi w interfejsie lub wywołaj `POST http://127.0.0.1:8000/api/seed`.

### Zatrzymanie kontenerów
```bash
docker compose down
```
*(Dodaj `-v`, jeśli chcesz usunąć również wolumen `pgdata` z bazą danych).*

---

## Endpointy API

| Metoda | Ścieżka | Opis |
| :--- | :--- | :--- |
| `GET` | `/` | Interfejs webowy dashboardu (HTML / Jinja2) |
| `GET` | `/api/health` | Status kondycji i wersja aplikacji (`{"status": "ok", "version": "1.1.0"}`) |
| `GET` | `/api/stats` | Statystyki KPI (produkty, okazje, potencjalne oszczędności, liczba sprawdzeń i alertów) |
| `GET` | `/api/products` | Lista produktów (filtry: `active_only`, `store`, `category`, `below_target`) |
| `POST` | `/api/products` | Dodanie nowego produktu do monitorowania (status `201`) |
| `GET` | `/api/products/{product_id}` | Szczegóły produktu wraz z historią cen i powiadomień |
| `GET` | `/api/products/{product_id}/analytics` | Analityka produktu: Deal Score (0–100), rekomendacja zakupu, trend, mediana i zmiana % |
| `PATCH` | `/api/products/{product_id}` | Aktualizacja produktu (np. progu cenowego, kategorii, statusu aktywności, selektora CSS) |
| `DELETE` | `/api/products/{product_id}` | Usunięcie produktu wraz z powiązaną historią (status `204`) |
| `POST` | `/api/products/{product_id}/check` | Natychmiastowe sprawdzenie ceny wybranego produktu |
| `POST` | `/api/check-all` | Ręczne uruchomienie cyklu sprawdzania dla wszystkich aktywnych produktów |
| `GET` | `/api/analytics/overview` | Podsumowanie i porównanie sklepów, lista kategorii oraz Top 5 okazji wg Deal Score |
| `GET` | `/api/export/json` | Eksport listy monitorowanych produktów do pliku JSON |
| `POST` | `/api/import/json` | Import produktów z JSON (z walidacją anty-SSRF i deduplikacją URL) |
| `GET` | `/api/notifications` | Historia wysłanych/symulowanych powiadomień (parametr `limit`, domyślnie `50`) |
| `POST` | `/api/seed` | Zasilenie bazy przykładowym zestawem produktów i 30-dniową historią cen |

---

## Zmienne środowiskowe (`.env`)

| Zmienna | Wartość domyślna | Opis |
| :--- | :--- | :--- |
| `POSTGRES_USER` | `postgres` | Użytkownik bazy danych PostgreSQL |
| `POSTGRES_PASSWORD` | `postgres` | Hasło do bazy PostgreSQL (zmień w `.env`) |
| `POSTGRES_DB` | `price_monitor` | Nazwa bazy danych PostgreSQL |
| `DATABASE_URL` | `postgresql+psycopg://postgres:postgres@db:5432/price_monitor` | Ciąg połączenia SQLAlchemy 2.0 |
| `CHECK_INTERVAL_MINUTES` | `30` | Interwał cyklicznego sprawdzania cen (minuty) |
| `REQUEST_TIMEOUT` | `15` | Limit czasu zapytania HTTP scrapera (sekundy) |
| `ALERT_COOLDOWN_MINUTES` | `60` | Minimalny odstęp między kolejnymi alertami dla tego samego produktu |
| `USER_AGENT` | `Mozilla/5.0 (compatible; PriceMonitorBot/1.0)` | Nagłówek `User-Agent` zapytań HTTP |
| `SMTP_HOST` / `SMTP_PORT` | *(puste)* / `587` | Serwer i port SMTP (STARTTLS) dla powiadomień e-mail |
| `SMTP_USER` / `SMTP_PASSWORD` | *(puste)* | Dane logowania do serwera SMTP |
| `SMTP_FROM` / `SMTP_TO` | *(puste)* | Adres nadawcy i odbiorcy alertów e-mail |
| `DISCORD_WEBHOOK_URL` | *(puste)* | Opcjonalny adres webhooka Discord |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | *(puste)* | Opcjonalny token bota oraz ID czatu Telegram |

---

## Testy (`pytest`)

Wszystkie testy (82 przypadki testowe) uruchamiają się lokalnie w pamięci (SQLite + `FastAPI TestClient`) bez uruchamiania żadnego serwera sieciowego:

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
pytest -v
```

---

## Struktura projektu

```text
price-monitor/
├── app/                       # Backend FastAPI, modele SQLAlchemy, scraper, notifier, scheduler
│   ├── config.py              # Konfiguracja Pydantic Settings (.env)
│   ├── database.py            # Silnik i sesje SQLAlchemy 2.0
│   ├── main.py                # Aplikacja FastAPI i endpointy REST + dashboard
│   ├── models.py              # Modele ORM: Product, PriceHistory, NotificationLog
│   ├── notifier.py            # Alerty Email / Discord / Telegram / Console + cooldown
│   ├── scheduler.py           # Harmonogram APScheduler (cykliczne sprawdzanie + --once)
│   ├── schemas.py             # Schematy Pydantic v2 i walidacja anty-SSRF
│   ├── scraper.py             # Ekstrakcja cen (CSS, JSON-LD, meta, mock://)
│   ├── services.py            # Logika biznesowa, KPI i dane przykładowe
│   ├── static/                # Skrypty JS i style CSS dashboardu
│   └── templates/             # Szablony Jinja2
├── docs/                      # Statyczne Live Demo bez serwera (file:// oraz GitHub Pages)
├── tests/                     # Testy jednostkowe i integracyjne (pytest)
├── Dockerfile                 # Obraz python:3.12-slim z nieuprzywilejowanym użytkownikiem appuser
├── docker-compose.yml         # PostgreSQL 16 + FastAPI (127.0.0.1:8000) + Scheduler
├── .env.example               # Szablon konfiguracji zmiennych środowiskowych
├── LIVE_DEMO_GUIDE.md         # Przewodnik publikacji Live Demo (lokalnie, GitHub Pages, chmura)
└── README.md                  # Dokumentacja projektu
```
