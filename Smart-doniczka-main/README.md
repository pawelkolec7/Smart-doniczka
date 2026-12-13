# FloraWatch

System automatycznej opieki nad roślinami oparty na Raspberry Pi 3B+. Monitoruje temperaturę, wilgotność powietrza, nasłonecznienie oraz wilgotność gleby - i podlewa roślinę automatycznie, gdy zajdzie potrzeba.

---

## Funkcje

- **Odczyt czujników** - temperatura i wilgotność (DHT11), natężenie światła (BH1750)
- **Monitorowanie gleby** - automatyczne podlewanie po wykryciu suchej gleby
- **Harmonogram podlewania** - podlewanie o wybranych godzinach, konfigurowalne przez UI
- **Ręczne podlewanie** - przycisk w interfejsie webowym
- **Wykresy historyczne** - paginowany podgląd danych z czujników
- **Ciekawostki o roślinach** - generowane przez AI (Gemini API)
- **Ustawienia automatyzacji** - czas cooldownu, próg nasłonecznienia, włączanie/wyłączanie monitorowania gleby, interwał sprawdzania

---

## Sprzęt

| Komponent | Opis |
|---|---|
| Raspberry Pi 3B+ | Główny komputer |
| DHT11 | Czujnik temperatury i wilgotności powietrza (GPIO 4) |
| BH1750 | Czujnik natężenia światła (I2C) |
| Czujnik wilgotności gleby | Wyjście cyfrowe (GPIO 17) |
| Pompa wodna | Sterowanie przez GPIO 27 |
| Przekaźnik / tranzystor | Sterowanie pompą (GPIO 22) |

---

## Wymagania

### Python

```
Flask
RPi.GPIO
adafruit-circuitpython-dht
smbus
requests
python-dotenv
```

Instalacja na Raspberry Pi:

```bash
pip install flask RPi.GPIO adafruit-circuitpython-dht smbus2 requests python-dotenv
```

### Plik `.env`

Utwórz plik `.env` w katalogu projektu:

```env
GEMINI_API_KEY=twój_klucz_api
GEMINI_API_URL=https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-lite:generateContent
```

Klucz Gemini API możesz wygenerować bezpłatnie na [aistudio.google.com](https://aistudio.google.com).

---

## Uruchomienie

```bash
python main.py
```

Interfejs webowy dostępny pod adresem: `http://<ip-raspberry>:1234`

---

## Struktura projektu

```
doniczka/
├── main.py                  # Backend Flask + logika czujników
├── sensor_data.db           # Baza SQLite (tworzona automatycznie)
├── .env                     # Klucze API i konfiguracja
└── templates/
    ├── index.html           # Główny panel
    └── charts.html          # Wykresy historyczne
```

---

## API

| Metoda | Endpoint | Opis |
|---|---|---|
| GET | `/latest-data` | Ostatni odczyt czujników |
| GET | `/api/data` | Ostatnie 100 rekordów |
| GET | `/api/data-paginated` | Dane z paginacją (`?limit=10&offset=0`) |
| POST | `/api/water` | Manualne podlewanie (`{"duration": 3}`) |
| GET | `/api/plant-fact` | Losowa ciekawostka o roślinach |
| GET | `/api/schedule` | Pobierz harmonogram podlewania |
| POST | `/api/schedule` | Dodaj wpis (`{"hour": 8, "minute": 0, "duration": 5}`) |
| DELETE | `/api/schedule/<id>` | Usuń wpis z harmonogramu |
| POST | `/api/schedule/<id>/toggle` | Włącz / wyłącz wpis |
| GET | `/api/settings` | Pobierz ustawienia automatyzacji |
| POST | `/api/settings` | Zaktualizuj ustawienia |

### Przykład - ustawienia automatyzacji

```json
{
  "cooldown_minutes": 30,
  "max_lux": 4000,
  "soil_monitoring_enabled": true,
  "soil_check_interval_seconds": 10
}
```

`cooldown_minutes` - minimalny czas między automatycznymi podlewaniami  
`max_lux` - powyżej tej wartości nasłonecznienia podlewanie jest wstrzymywane  
`soil_monitoring_enabled` - włącza/wyłącza monitoring wilgotności gleby  
`soil_check_interval_seconds` - co ile sekund sprawdzana jest wilgotność gleby

---

## Baza danych

SQLite (`sensor_data.db`), tabele tworzone automatycznie przy pierwszym uruchomieniu:

- `sensor_data` - odczyty czujników (timestamp, temperatura, wilgotność, światło)
- `watering_schedule` - harmonogram podlewania
- `settings` - ustawienia automatyzacji (jeden wiersz, `id = 1`)
