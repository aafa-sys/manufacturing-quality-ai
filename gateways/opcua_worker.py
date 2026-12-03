import asyncio
import os
from dotenv import load_dotenv
from asyncua import Client
from db_pool import get_db_connection, return_db_connection

load_dotenv()

async def main():
    while True:
        try:
            opcua_host = os.getenv("OPCUA_HOST", "host.docker.internal")
            async with Client(url=f"opc.tcp://{opcua_host}:4840") as client:
                idx = await client.get_namespace_index("http://pabrik.local")
                pabrik = await client.nodes.objects.get_child(f"{idx}:Pabrik")
                suhu = await (await pabrik.get_child(f"{idx}:Suhu")).read_value()

                conn = get_db_connection()
                try:
                    cur = conn.cursor()
                    cur.execute("INSERT INTO industrial_data (sumber, suhu) VALUES ('opcua', %s)", (suhu,))
                    conn.commit()
                    cur.close()
                    print(f"[OPCUA] Suhu {suhu} tersimpan.")
                except Exception as e:
                    print(f"[OPCUA] Gagal simpan ke DB: {e}")
                    conn.rollback()
                finally:
                    return_db_connection(conn)

        except Exception as e:
            print(f"[OPCUA] Error: {e}")
        await asyncio.sleep(5)

if __name__ == "__main__":
    asyncio.run(main())