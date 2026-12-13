import sqlite3
import time
import os
from datetime import datetime
from flask import Flask, render_template, request, jsonify
import RPi.GPIO as GPIO
import board
import adafruit_dht
import smbus
from threading import Thread
import requests
from dotenv import load_dotenv

load_dotenv()

# --- Konfiguracja czujników ---
dht_device = adafruit_dht.DHT11(board.D4)

DEVICE = 0x23
ONE_TIME_HIGH_RES_MODE = 0x20
bus = smbus.SMBus(1)

SOIL_SENSOR_PIN = 17
BUTTON_CONTROL_PIN = 22
PUMP_PIN = 27

GPIO.setmode(GPIO.BCM)
GPIO.setup(SOIL_SENSOR_PIN, GPIO.IN)
GPIO.setup(BUTTON_CONTROL_PIN, GPIO.OUT)
GPIO.setup(PUMP_PIN, GPIO.OUT)
GPIO.output(BUTTON_CONTROL_PIN, GPIO.LOW)
GPIO.output(PUMP_PIN, GPIO.LOW)

# --- Zmienne globalne ---
CURRENT_LIGHT_LEVEL = 0

# --- Flask ---
app = Flask(__name__)

# --- SQLite ---
DATABASE = "sensor_data.db"

# --- Gemini API ---
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_API_URL = os.getenv("GEMINI_API_URL")

# --- Harmonogram podlewania ---
watering_schedule = []

def init_db():
    """Tworzy bazę danych, jeśli jeszcze nie istnieje."""
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS sensor_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            temperature REAL,
            humidity REAL,
            light_level REAL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS watering_schedule (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            hour INTEGER NOT NULL,
            minute INTEGER NOT NULL,
            duration INTEGER NOT NULL DEFAULT 5,
            active INTEGER NOT NULL DEFAULT 1
        )
    """)
    # Tabela ustawień automatyzacji
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            cooldown_minutes INTEGER NOT NULL DEFAULT 30,
            max_lux INTEGER NOT NULL DEFAULT 4000,
            soil_monitoring_enabled INTEGER NOT NULL DEFAULT 1,
            soil_check_interval_seconds INTEGER NOT NULL DEFAULT 5
        )
    """)
    # Wstaw domyślne wartości, jeśli tabela jest pusta
    cursor.execute("INSERT OR IGNORE INTO settings (id, cooldown_minutes, max_lux, soil_monitoring_enabled, soil_check_interval_seconds) VALUES (1, 30, 4000, 1, 5)")
    # Migracja: dodaj nowe kolumny jeśli tabela już istniała
    for col, definition in [
        ("soil_monitoring_enabled", "INTEGER NOT NULL DEFAULT 1"),
        ("soil_check_interval_seconds", "INTEGER NOT NULL DEFAULT 5"),
    ]:
        try:
            cursor.execute(f"ALTER TABLE settings ADD COLUMN {col} {definition}")
        except sqlite3.OperationalError:
            pass
    
    conn.commit()
    conn.close()

def insert_data(temperature, humidity, light_level):
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    cursor.execute("""
        INSERT INTO sensor_data (timestamp, temperature, humidity, light_level)
        VALUES (?, ?, ?, ?)
    """, (now, temperature, humidity, light_level))
    conn.commit()
    conn.close()

def get_data(limit=100):
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT timestamp, temperature, humidity, light_level
        FROM sensor_data
        ORDER BY timestamp DESC
        LIMIT ?
    """, (limit,))
    data = cursor.fetchall()
    conn.close()
    return data

def get_latest_data():
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT timestamp, temperature, humidity, light_level
        FROM sensor_data
        ORDER BY timestamp DESC
        LIMIT 1
    """)
    data = cursor.fetchone()
    conn.close()
    return data

def get_schedule_from_db():
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    cursor.execute("SELECT id, hour, minute, duration, active FROM watering_schedule ORDER BY hour, minute")
    data = cursor.fetchall()
    conn.close()
    return data

# --- Funkcje pomocnicze ---
def read_sensors():
    temperature, humidity = None, None
    try:
        temperature = dht_device.temperature
        humidity = dht_device.humidity
    except RuntimeError as error:
        print(f"Błąd odczytu DHT: {error.args[0]}")
    except Exception as e:
        print(f"Błąd krytyczny DHT: {e}")

    try:
        data = bus.read_i2c_block_data(DEVICE, ONE_TIME_HIGH_RES_MODE)
        light_level = (data[0] << 8) | data[1]
    except:
        light_level = None
        
    return temperature, humidity, light_level

def calculate_average(data):
    if len(data) > 2:
        data.remove(max(data))
        data.remove(min(data))
    return sum(data) / len(data) if data else None

def activate_pump(duration=2):
    """Uruchamia pompę na podany czas w sekundach."""
    GPIO.output(BUTTON_CONTROL_PIN, GPIO.HIGH)
    GPIO.output(PUMP_PIN, GPIO.HIGH)
    time.sleep(duration)
    GPIO.output(PUMP_PIN, GPIO.LOW)
    GPIO.output(BUTTON_CONTROL_PIN, GPIO.LOW)

# --- Gemini API ---
def get_plant_fact():
    """Pobiera ciekawostkę o roślinach z Gemini API."""
    try:
        payload = {
            "contents": [{
                "parts": [{
                    "text": (
                        "Podaj jedną krótką, interesującą ciekawostkę o roślinach lub ich pielęgnacji. "
                        "Odpowiedź powinna być po polsku, mieć maksymalnie 2-3 zdania i zaczynać się od "
                        "słów 'Czy wiesz, że...'. Nie używaj formatowania markdown."
                    )
                }]
            }]
        }
        response = requests.post(
            f"{GEMINI_API_URL}?key={GEMINI_API_KEY}",
            headers={"Content-Type": "application/json"},
            json=payload,
            timeout=10
        )
        response.raise_for_status()
        result = response.json()
        text = result["candidates"][0]["content"]["parts"][0]["text"]
        return text.strip()
    except Exception as e:
        print(f"Błąd Gemini API: {e}")
        return "Czy wiesz, że rośliny potrafią komunikować się ze sobą poprzez sieć grzybni w glebie, zwaną 'wood wide web'?"

# --- Wątek w tle: odczyt i zapis danych ---
def background_task():
    global CURRENT_LIGHT_LEVEL
    while True:
        temperature_readings = []
        humidity_readings = []
        light_level_readings = []

        for _ in range(10):
            temperature, humidity, light_level = read_sensors()
            if temperature is not None:
                temperature_readings.append(temperature)
            if humidity is not None:
                humidity_readings.append(humidity)
            if light_level is not None:
                light_level_readings.append(light_level)
                CURRENT_LIGHT_LEVEL = light_level # Zapis światła na żywo dla innych wątków
            time.sleep(6)

        avg_temperature = calculate_average(temperature_readings)
        avg_humidity = calculate_average(humidity_readings)
        avg_light_level = calculate_average(light_level_readings)

        insert_data(avg_temperature, avg_humidity, avg_light_level)
        time.sleep(1) # Można zmienić na 240 s

# --- Wątek monitorowania wilgotności gleby (INTELIGENTNY) ---
def monitor_soil_moisture():
    last_watered_time = 0

    while True:
        try:
            # Pobieramy bieżące ustawienia z bazy
            conn = sqlite3.connect(DATABASE)
            cursor = conn.cursor()
            cursor.execute("SELECT cooldown_minutes, max_lux, soil_monitoring_enabled, soil_check_interval_seconds FROM settings WHERE id = 1")
            row = cursor.fetchone()
            conn.close()

            if row:
                cooldown_seconds = row[0] * 60
                max_lux = row[1]
                monitoring_enabled = bool(row[2])
                check_interval = max(1, row[3])
            else:
                cooldown_seconds = 30 * 60
                max_lux = 4000
                monitoring_enabled = True
                check_interval = 5

            if not monitoring_enabled:
                time.sleep(check_interval)
                continue

            # Sprawdzamy czy gleba jest sucha
            if GPIO.input(SOIL_SENSOR_PIN) == GPIO.HIGH:
                current_time = time.time()

                # Sprawdzamy opóźnienie
                if (current_time - last_watered_time) > cooldown_seconds:

                    # Sprawdzamy światło
                    if CURRENT_LIGHT_LEVEL <= max_lux:
                        print(f"[AUTO] Sucha gleba, podlewam. Światło ok: {CURRENT_LIGHT_LEVEL} lux")
                        activate_pump(duration=3)
                        last_watered_time = time.time()
                    else:
                        print(f"[AUTO] Sucha gleba, ale za jasno ({CURRENT_LIGHT_LEVEL} lux). Czekam...")

        except Exception as e:
            print(f"Błąd w monitorze gleby: {e}")
            check_interval = 5

        time.sleep(check_interval)

# --- Wątek harmonogramowania podlewania ---
def schedule_task():
    last_triggered = {}

    while True:
        now = datetime.now()
        schedule = get_schedule_from_db()

        for row in schedule:
            entry_id, hour, minute, duration, active = row
            if not active:
                continue

            if now.hour == hour and now.minute == minute:
                last = last_triggered.get(entry_id)
                if last is None or (now - last).total_seconds() > 60:
                    print(f"[HARMONOGRAM] Uruchamiam pompę o {hour:02d}:{minute:02d} na {duration}s")
                    activate_pump(duration=duration)
                    last_triggered[entry_id] = now

        time.sleep(30)

Thread(target=monitor_soil_moisture, daemon=True).start()
Thread(target=schedule_task, daemon=True).start()

# --- Trasy Flask ---
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/latest-data")
def latest_data():
    data = get_latest_data()
    if data:
        timestamp, temperature, humidity, light_level = data
        return jsonify({
            "timestamp": timestamp,
            "temperature": temperature,
            "humidity": humidity,
            "light_level": light_level
        })
    return jsonify({})

@app.route("/charts")
def charts():
    data = get_data(limit=100)
    return render_template("charts.html", data=data)

@app.route("/api/data")
def api_data():
    data = get_data(limit=100)
    return jsonify(data)

@app.route("/api/data-paginated")
def api_data_paginated():
    limit = int(request.args.get("limit", 10))
    offset = int(request.args.get("offset", 0))
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT timestamp, temperature, humidity, light_level
        FROM sensor_data
        ORDER BY timestamp DESC
        LIMIT ? OFFSET ?
    """, (limit, offset))
    data = cursor.fetchall()
    conn.close()
    return jsonify(data)

@app.route("/api/water", methods=["POST"])
def water_plants():
    try:
        duration = int(request.json.get("duration", 2)) if request.is_json else 2
        Thread(target=activate_pump, args=(duration,), daemon=True).start()
        return jsonify({"message": f"Podlewanie rozpoczęte ({duration}s)!"}), 200
    except Exception as e:
        return jsonify({"message": f"Błąd podlewania: {str(e)}"}), 500

@app.route("/api/plant-fact")
def plant_fact():
    fact = get_plant_fact()
    return jsonify({"fact": fact})

@app.route("/api/schedule", methods=["GET"])
def get_schedule():
    schedule = get_schedule_from_db()
    result = [
        {"id": row[0], "hour": row[1], "minute": row[2], "duration": row[3], "active": bool(row[4])}
        for row in schedule
    ]
    return jsonify(result)

@app.route("/api/schedule", methods=["POST"])
def add_schedule():
    data = request.json
    hour = int(data.get("hour", 0))
    minute = int(data.get("minute", 0))
    duration = int(data.get("duration", 5))

    if not (0 <= hour <= 23) or not (0 <= minute <= 59) or not (1 <= duration <= 60):
        return jsonify({"message": "Nieprawidłowe dane"}), 400

    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO watering_schedule (hour, minute, duration, active) VALUES (?, ?, ?, 1)",
        (hour, minute, duration)
    )
    conn.commit()
    new_id = cursor.lastrowid
    conn.close()
    return jsonify({"message": "Dodano wpis", "id": new_id}), 201

@app.route("/api/schedule/<int:entry_id>", methods=["DELETE"])
def delete_schedule(entry_id):
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM watering_schedule WHERE id = ?", (entry_id,))
    conn.commit()
    conn.close()
    return jsonify({"message": "Usunięto wpis"}), 200

@app.route("/api/schedule/<int:entry_id>/toggle", methods=["POST"])
def toggle_schedule(entry_id):
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    cursor.execute("UPDATE watering_schedule SET active = NOT active WHERE id = ?", (entry_id,))
    conn.commit()
    conn.close()
    return jsonify({"message": "Zmieniono status"}), 200

# --- Trasy Ustawień Automatyzacji ---
@app.route("/api/settings", methods=["GET"])
def get_settings():
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    cursor.execute("SELECT cooldown_minutes, max_lux, soil_monitoring_enabled, soil_check_interval_seconds FROM settings WHERE id = 1")
    row = cursor.fetchone()
    conn.close()
    if row:
        return jsonify({
            "cooldown_minutes": row[0],
            "max_lux": row[1],
            "soil_monitoring_enabled": bool(row[2]),
            "soil_check_interval_seconds": row[3],
        })
    return jsonify({"cooldown_minutes": 30, "max_lux": 4000, "soil_monitoring_enabled": True, "soil_check_interval_seconds": 5})

@app.route("/api/settings", methods=["POST"])
def update_settings():
    data = request.json
    cooldown = int(data.get("cooldown_minutes", 30))
    max_lux = int(data.get("max_lux", 4000))
    enabled = 1 if data.get("soil_monitoring_enabled", True) else 0
    interval = max(1, int(data.get("soil_check_interval_seconds", 5)))

    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE settings SET cooldown_minutes = ?, max_lux = ?, soil_monitoring_enabled = ?, soil_check_interval_seconds = ? WHERE id = 1",
        (cooldown, max_lux, enabled, interval)
    )
    conn.commit()
    conn.close()
    return jsonify({"message": "Zapisano ustawienia automatyzacji!"}), 200

if __name__ == "__main__":
    init_db()
    Thread(target=background_task, daemon=True).start()
    app.run(host="0.0.0.0", port=1234)
