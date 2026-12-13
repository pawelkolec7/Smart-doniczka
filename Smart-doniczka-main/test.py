import smbus2
import time

# Adres I2C czujnika BH1750
DEVICE = 0x23 
# Tryb wysokiej rozdzielczości (High Res Mode)
CONTINUOUS_HIGH_RES_MODE = 0x10

bus = smbus2.SMBus(1)

def read_light():
    # Odczyt danych z czujnika
    data = bus.read_i2c_block_data(DEVICE, CONTINUOUS_HIGH_RES_MODE, 2)
    # Konwersja bajtów na luks zgodnie z dokumentacją
    result = (data[1] + (data[0] << 8)) / 1.2
    return result

print("Test czujnika BH1750... Naciśnij Ctrl+C aby wyjść.")

try:
    while True:
        lux = read_light()
        print(f"Natężenie światła: {lux:.2f} lx")
        
        if lux < 10:
            print("Status: Bardzo ciemno")
        elif lux < 200:
            print("Status: Oświetlenie pokojowe")
        else:
            print("Status: Jasno / Słońce")
            
        time.sleep(1)
except KeyboardInterrupt:
    print("\nKoniec testu.")
