import time
import os
import psycopg2
from dotenv import load_dotenv
from pymodbus.client import ModbusTcpClient

load_dotenv()

while True:
    client = None
    try:
        # Pakai IP pasti yang tadi kita temuin
        plc_host = os.getenv("PLC_HOST", "192.168.65.254")
        
        # Kasih timeout 2 detik biar nggak nge-hang
        client = ModbusTcpClient(host=plc_host, port=5020, timeout=2)

        if client.connect():
            print("[PLC] Terhubung ke simulator! Membaca data...")
            
            # WAJIB pakai slave=1 untuk pymodbus versi baru
            hasil = client.read_holding_registers(address=0, count=4, slave=1)

            if not hasil.isError():
                suhu = hasil.registers[0]
                conn = psycopg2.connect(
                    host=os.getenv("DB_HOST"), port=os.getenv("DB_PORT"),
                    dbname=os.getenv("DB_NAME"), user=os.getenv("DB_USER"),
                    password=os.getenv("DB_PASSWORD")
                )
                cur = conn.cursor()
                cur.execute("INSERT INTO industrial_data (sumber, suhu) VALUES ('plc', %s)", (suhu,))
                conn.commit()
                conn.close()
                print(f"[PLC] Sukses! Suhu {suhu} tersimpan.")
            else:
                print(f"[PLC] Modbus Error: {hasil}")
        else:
            print(f"[PLC] Gagal konek ke {plc_host}")

    except Exception as e:
        print(f"[PLC] Error Sistem: {e}")
    
    finally:
        # INI YANG BIKIN NYANGKUT KEMARIN: Koneksi wajib ditutup!
        if client:
            client.close()
            
    time.sleep(5) # Jeda 5 detik sebelum nembak lagi