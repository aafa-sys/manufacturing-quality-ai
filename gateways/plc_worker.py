import time
import os
from dotenv import load_dotenv
from pymodbus.client import ModbusTcpClient
from db_pool import get_db_connection, return_db_connection

load_dotenv()

while True:
    client = None
    try:
        plc_host = os.getenv("PLC_HOST", "192.168.65.254")
        client = ModbusTcpClient(host=plc_host, port=5020, timeout=2)

        if client.connect():
            print("[PLC] Terhubung! Membaca data...")
            hasil = client.read_holding_registers(address=0, count=4, slave=1)

            if not hasil.isError():
                suhu = hasil.registers[0]
                
                conn = get_db_connection()
                try:
                    cur = conn.cursor()
                    cur.execute("INSERT INTO industrial_data (sumber, suhu) VALUES ('plc', %s)", (suhu,))
                    conn.commit()
                    cur.close()
                    print(f"[PLC] Sukses! Suhu {suhu} tersimpan.")
                except Exception as e:
                    print(f"[PLC] Gagal simpan ke DB: {e}")
                    conn.rollback()
                finally:
                    return_db_connection(conn)
        else:
            print(f"[PLC] Gagal konek ke {plc_host}")

    except Exception as e:
        print(f"[PLC] Error Sistem: {e}")
    finally:
        if client:
            client.close()
    time.sleep(5)