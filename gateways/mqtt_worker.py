import paho.mqtt.client as mqtt
import os
from dotenv import load_dotenv
from db_pool import get_db_connection, return_db_connection # <-- Import pool

load_dotenv()

def simpan_ke_db(suhu):
    conn = get_db_connection() # <-- Pinjam koneksi 
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO industrial_data (sumber, suhu) VALUES ('mqtt', %s)", (suhu,))
        conn.commit()
        cur.close()
        print(f"[MQTT] Suhu {suhu} tersimpan.")
    except Exception as e:
        print(f"[MQTT] Gagal simpan: {e}")
        conn.rollback() # <-- Batalkan kalau error
    finally:
        return_db_connection(conn) # <-- Balikin ke kolam (JANGAN conn.close())

def on_message(client, userdata, msg):
    suhu = float(msg.payload.decode())
    simpan_ke_db(suhu)

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
client.on_message = on_message
client.connect(os.getenv("MQTT_HOST"), 1883)
client.subscribe("pabrik/suhu")
print("[MQTT] Worker jalan...")
client.loop_forever()