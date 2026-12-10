import time, os, psycopg2
from dotenv import load_dotenv
from pymodbus.client import ModbusTcpClient
load_dotenv()

while True: # (1) Looping terus-terusan
    try:
        # (2) Buka koneksi ke PLC (pakai host.docker.internal)
        client = ModbusTcpClient(os.getenv("PLC_HOST", "host.docker.internal"), port=5020)
        if client.connect():
            # (3) Baca 4 data dari alamat 0
            hasil = client.read_holding_registers(address=0, count=4) 
            if not hasil.isError():
                suhu = hasil.registers[0] # (4) Ambil register pertama (suhu)
                
                # (5) Simpan ke DB
                conn = psycopg2.connect(host=os.getenv("DB_HOST"), port=os.getenv("DB_PORT"), dbname=os.getenv("DB_NAME"), user=os.getenv("DB_USER"), password=os.getenv("DB_PASSWORD"))
                cur = conn.cursor()
                cur.execute("INSERT INTO industrial_data (sumber, suhu) VALUES ('plc', %s)", (suhu,))
                conn.commit()
                conn.close()
                print(f"[PLC] Suhu {suhu} tersimpan.")
            client.close() # (6) Tutup koneksi biar nggak numpuk
    except Exception as e:
        print(f"[PLC] Error: {e}")
    time.sleep(5) # (7) Istirahat 5 detik, baru ulangi