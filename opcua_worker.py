import asyncio, os, psycopg2
from dotenv import load_dotenv
from asyncua import Client
load_dotenv()

async def main(): # (1) Wajib async karena library asyncua
    while True: # (2) Polling tiap beberapa detik
        try:
            # (3) Konek ke OPC UA Server (host.docker.internal)
            async with Client(url=f"opc.tcp://{os.getenv('OPCUA_HOST', 'host.docker.internal')}:4840") as client:
                idx = await client.get_namespace_index("http://pabrik.local") # (4) Cari ID namespace
                pabrik = await client.nodes.objects.get_child(f"{idx}:Pabrik")  # (5) Buka folder Pabrik
                suhu = await (await pabrik.get_child(f"{idx}:Suhu")).read_value() # (6) Baca nilai suhu
                
                # (7) Simpan ke DB
                conn = psycopg2.connect(host=os.getenv("DB_HOST"), port=os.getenv("DB_PORT"), dbname=os.getenv("DB_NAME"), user=os.getenv("DB_USER"), password=os.getenv("DB_PASSWORD"))
                cur = conn.cursor()
                cur.execute("INSERT INTO industrial_data (sumber, suhu) VALUES ('opcua', %s)", (suhu,))
                conn.commit()
                conn.close()
                print(f"[OPCUA] Suhu {suhu} tersimpan.")
        except Exception as e:
            print(f"[OPCUA] Error: {e}")
        await asyncio.sleep(5) # (8) Istirahat 5 detik

if __name__ == "__main__":
    asyncio.run(main())