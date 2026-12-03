# Przewodnik uruchomienia i publikacji Live Demo

Ten przewodnik opisuje **bezpieczne, bezserwerowe Live Demo** projektu — dostępne zarówno jako publiczny link na **GitHub Pages**, jak i lokalnie bezpośrednio z dysku (całkowicie za darmo i bez wystawiania żadnego serwera).

- **Publiczne Live Demo (GitHub Pages):** **[https://keslid.github.io/price-monitor/](https://keslid.github.io/price-monitor/)**
- **Repozytorium GitHub:** **[https://github.com/KesLid/price-monitor](https://github.com/KesLid/price-monitor)**

---

## Krok 1: Natychmiastowy podgląd lokalny (ZERO serwera)

Wersja demonstracyjna w folderze `docs/` jest w 100% statyczna (HTML + CSS + JS) i działa bezpośrednio z dysku. **Nie otwiera żadnego portu sieciowego**, więc nikt z sieci lokalnej ani z Internetu nie ma do niej dostępu.

1. Otwórz folder projektu w Eksploratorze plików:
   `C:\Users\Admin\.gemini\antigravity\scratch\price-monitor\docs`
2. Kliknij dwukrotnie plik **`index.html`** (otworzy się w domyślnej przeglądarce pod adresem `file:///...`).
3. Gotowe! Możesz od razu przetestować wszystkie funkcje dashboardu (v1.1):
   - przełączanie produktów, analizę **Deal Score (0–100)**, trendu, mediany i polskiej rekomendacji zakupu oraz podgląd interaktywnego wykresu historii cen z przełącznikiem zakresu (`7D` / `14D` / `30D` / `Wszystko`),
   - widget **Porównanie sklepów**, kategorie produktów oraz prawdziwe linki do ofert w polskich sklepach,
   - przycisk **„Symuluj cykl sprawdzania (Cron)”** — symuluje pracę harmonogramu Docker, aktualizuje ceny i generuje alerty po przekroczeniu progu,
   - dodawanie nowych produktów, edycję progu cenowego, filtrowanie i sortowanie po Deal Score,
   - eksport historii cen do **CSV**, **eksport/import listy produktów w JSON** oraz przycisk **„Resetuj dane demo”** (zmiany zapisują się lokalnie w `localStorage` Twojej przeglądarki).

---

## Krok 2: Aktualizacja repozytorium na GitHub

Repozytorium jest już opublikowane pod adresem **[https://github.com/KesLid/price-monitor](https://github.com/KesLid/price-monitor)** z poprawnym plikiem `.gitignore` (dzięki czemu `.env`, `.venv` i cache Pythona nigdy nie trafią do repozytorium).

Gdy w przyszłości wprowadzisz lokalne zmiany i zechcesz je zaktualizować na GitHubie (oraz automatycznie odświeżyć Live Demo):

```powershell
cd C:\Users\Admin\.gemini\antigravity\scratch\price-monitor

# Sprawdź przed wysłaniem, że na liście nie ma pliku .env
git status

# Zapisz zmiany i wyślij na GitHub
git add -A
git commit -m "Opis wprowadzonych zmian"
git push origin main
```

---

## Krok 3: Darmowe Live Demo na GitHub Pages (`/docs`)

GitHub Pages udostępnia wyłącznie statyczne pliki HTML/CSS/JS z folderu `/docs` z gałęzi `main`. Nie uruchamia żadnego serwera backendowego ani bazy danych — dzięki temu masz **stały link do CV przy zerowym ryzyku włamania i zerowych kosztach utrzymania**:

```text
https://keslid.github.io/price-monitor/
```

Ten link możesz bezpośrednio wkleić do CV, na LinkedIn oraz w opisie repozytorium GitHub. Ustawienia publikacji możesz w każdej chwili sprawdzić w repozytorium: **Settings -> Pages** (`Deploy from a branch` -> `main` -> `/docs`).

---

## Krok 4 (Opcjonalnie): Pełny deployment Full-Stack w chmurze (Render / Railway)

> **Kiedy warto?** Dopiero wtedy, gdy zechcesz uruchomić w chmurze prawdziwy backend Python + PostgreSQL z cyklicznym pobieraniem cen z realnych sklepów. Do samego portfolio i CV w zupełności wystarcza **Krok 3 (GitHub Pages)**.

Jeśli zdecydujesz się na pełny deployment w chmurze (np. [Render](https://render.com/) lub [Railway](https://railway.app/)):

1. **Baza danych PostgreSQL:** utwórz zarządzaną bazę PostgreSQL w panelu platformy (Render PostgreSQL / Railway Postgres) i skopiuj wygenerowany adres połączenia (`DATABASE_URL`).
   - Pamiętaj, aby schemat połączenia dla SQLAlchemy + psycopg v3 zaczynał się od `postgresql+psycopg://` (jeśli platforma zwraca `postgres://` lub `postgresql://`, zamień prefiks na `postgresql+psycopg://`).
2. **Usługa Web (FastAPI):**
   - Podłącz swoje repozytorium GitHub jako **Web Service** z typem środowiska **Docker** (platforma automatycznie wykorzysta plik `Dockerfile`).
   - Ustaw zmienne środowiskowe w panelu platformy (nie wrzucaj pliku `.env` do Gita!): `DATABASE_URL`, `CHECK_INTERVAL_MINUTES`, `ALERT_COOLDOWN_MINUTES` oraz opcjonalnie dane SMTP / Discord / Telegram.
   - Ścieżka healthcheck: `/api/health`.
3. **Harmonogram (Scheduler):**
   - Utwórz usługę typu **Background Worker** (lub **Cron Job** co 30 minut) korzystającą z tego samego repozytorium/obrazu `Dockerfile` z komendą startową:
     - dla ciągłego workera: `python -m app.scheduler`
     - dla cyklicznego Cron Joba: `python -m app.scheduler --once`
4. **Bezpieczeństwo w chmurze:**
   - Jeśli wystawiasz prawdziwy backend publicznie, rozważ dodanie autoryzacji (np. Basic Auth / token API) przed udostępnieniem panelu edycji produktów, aby osoby trzecie nie mogły modyfikować Twojej listy monitorowanych ofert.
   - Do celów demonstracyjnych w CV najbezpieczniejszym rozwiązaniem pozostaje statyczne Live Demo z **Kroku 3 (GitHub Pages)**.
