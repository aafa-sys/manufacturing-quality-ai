import paho.mqtt.client as mqtt
import os, psycopg2
from dotenv import load_dotenv
load_dotenv()

def simpan_ke_db(suhu):
    try:
        # (1) Buka koneksi ke Database
        conn = psycopg2.connect(
            host=os.getenv("DB_HOST"), 
            port=os.getenv("DB_PORT"), 
            dbname=os.getenv("DB_NAME"), 
            user=os.getenv("DB_USER"), 
            password=os.getenv("DB_PASSWORD")
        )
        cur = conn.cursor()
        # (2) Tembak data ke tabel industrial_data, sumbernya 'mqtt'
        cur.execute("INSERT INTO industrial_data (sumber, suhu) VALUES ('mqtt', %s)", (suhu,))
        conn.commit() # (3) Simpan permanen!
        conn.close()
        print(f"[MQTT] Suhu {suhu} tersimpan.")
    except Exception as e:
        print(f"[MQTT] Gagal simpan: {e}")

def on_message(client, userdata, msg):
    suhu = float(msg.payload.decode()) # (4) Ubah teks jadi angka desimal
    simpan_ke_db(suhu)                 # (5) Panggil fungsi simpan

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1) # (6) Versi baru
client.on_message = on_message
client.connect(os.getenv("MQTT_HOST"), 1883) # (7) Konek ke container mqtt-broker
client.subscribe("pabrik/suhu")
print("[MQTT] Worker jalan...")
client.loop_forever() # (8) Nunggu pesan masuk selamanya