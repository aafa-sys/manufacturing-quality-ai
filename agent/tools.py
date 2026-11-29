import db
from analisis import hitung_kpi
_current_role = "operator"

def set_current_role(role: str):
    global _current_role
    _current_role = role

def get_current_role() -> str:
    return _current_role

def tool_get_batch(batch_id: str) :
    

    """Mengambil data batch dari database berdasarkan ID."""
    conn = db.get_agent_connection()
    try:
        data = db.fetch_batch(conn, batch_id)
        if not data:
            return f"Batch {batch_id} tidak ditemukan."
        
        return f"Batch: {data[1]}, Produk: {data[3]}, Plan: {data[6]}, Actual: {data[7]}, Reject: {data[8]}, Status: {data[9]}"
    except Exception as e:
        return f"Error:  {e}"
    finally:
        conn.close()



def tool_get_problematic(threshold :int = 20):
    "mengaambil batch bermasalah dengan reject di atas 20 bisa dicustom thresholdnya"
    conn = db.get_agent_connection()

    try:
        

        data = db.fetch_problematic_batches(conn,threshold)
        if not data:
            return f"tidak ada batch bermasalah > {threshold} "

        daftar_batch = []
        for row in data:
            teks = f" batch_no {row[1]}, produk {row[2]}, reject {row[7]}"
            daftar_batch.append(teks)

        hasil = f"ditemukan {len(data)} batch bermaslah(reject > {threshold}):\n"
        hasil += "\n".join(daftar_batch)

        return hasil
        

      
    except Exception as e:
        return f"Error: {e}"
    finally:
        conn.close()


def tool_get_kpi():
    conn = db.get_agent_connection()
    try:
        data = db.fetch_all_batches(conn)
        if not data:
            return f"tidak ada batch yang terdeteksi"
        kpi,_ = hitung_kpi(data)



        return f" daftar kpi produksi keseluruhan : {str(kpi)}"
    except Exception as e:
        return f"Error: {e}"

    finally:
        conn.close()


def tool_analyze_rejects():
    conn = db.get_agent_connection()
    try:
        data = db.fetch_reject_details(conn)
        if not data:
            return f"tidak ada reject"

        rekap ={}
        for row in data:
            kategori = row[1]
            qty = row[2]


            if kategori in rekap:
                rekap[kategori] += qty
            else:
                rekap[kategori] = qty
        hasil_urut = sorted(rekap.items(),key=lambda x: x[1], reverse=True)

        teks = "analisis kategori reject terbanyak:\n"
        for kat,total in hasil_urut:
            teks += f"- {kat}: {total} unit\n"

        return teks
    except Exception as e:
        return f"error analisis {e}"
    finally:
        conn.close()

def tool_generate_report(report_content: str):
    nama_file = "laporan_manufaktur.txt"
    try:
        with open(nama_file, "w",encoding="utf-8") as f:
            f.write(report_content)

        return f"laporan berhasil di simpan di{nama_file}"
    except Exception as e:
        return f"gagal menyimpan laporan {e}"

def tool_send_notification(penerima:str,pesan:str):
    """simulasi mengirim notifikasi (email/wa)"""

    try:

        print(f"[NOTIF] mengirim ke{penerima}: {pesan}")
        return f"notifikasi terkirim ke {penerima}"
    except Exception as e:
        return f"gagal mengirim notifikasi:{e}"

def tool_get_avg_reject():
    conn = db.get_agent_connection()
    try:
        data =db.fetch_all_batches(conn)
        if not data:
            return f"tidak ada reject terdeteksi"

        total_reject = 0
        for row in data:
            total_reject += row[7]



        rata_rata = total_reject / len(data)
        return f" rata_rata reject adalah {rata_rata} "
    except Exception as e:
        return f"gagal menghitung rata_rata {e}"
    finally:
        conn.close()

def tool_hapus_batch(batch_id: str):
    if get_current_role() not in ("admin", "manager"):
        return "AKSES DITOLAK: Hanya admin/manager yang bisa hapus batch."
    conn = db.get_writer_connection()
    try:
        hasil = db.soft_delete_batch(conn, batch_id)
        if not hasil:
            return f"GAGAL: batch {batch_id} tidak ditemukan."
        return f"SUKSES: batch {hasil} berhasil dihapus (soft delete)."
    except Exception as e:
        return f"GAGAL: {e}"
    finally:
        conn.close()


def tool_kirim_notifikasi(pesan: str):
    if get_current_role() not in ("admin", "manager"):
        return "AKSES DITOLAK: Hanya admin/manager yang bisa kirim notifikasi."
    print(f"[NOTIF KE BOS] {pesan}")
    return f"SUKSES: notifikasi terkirim ke bos. Pesan: '{pesan}'"


def tool_input_material(batch_id: str, material: str, qty: str):
    if get_current_role() not in ("admin", "manager"):
        return "AKSES DITOLAK: Hanya admin/manager yang bisa input material."
    conn = db.get_writer_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO raw_material (batch_id, material_name, qty) VALUES (%s, %s, %s)",
            (batch_id, material, qty)
        )
        conn.commit()
        cur.close()
        return f"SUKSES: material {material} ({qty}) untuk batch {batch_id} tersimpan."
    except Exception as e:
        conn.rollback()
        return f"GAGAL: {e}"
    finally:
        conn.close()
def tool_cek_semua_mesin():
    """ambil data terbaru per sumber industri (mqtt,plc,opcua)"""
    conn = db.get_agent_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
        SELECT DISTINCT ON (sumber) sumber, suhu, status, counter, alarm, waktu
        FROM industrial_data
        ORDER BY sumber, waktu DESC
        """)
        rows = cur.fetchall()
        cur.close()

        if not rows:
            return "belum ada data industri tersimpan"

        teks = "data terbaru per sumber industri: \n"
        for sumber, suhu, status, counter, alarm, waktu, in rows:
            teks += f"- {sumber}: suhu={suhu}, status={status}, counter={counter}, alarm={alarm}, waktu={waktu}\n"
        return teks
    except Exception as e:
        return f"error: {e}"
    finally:
        conn.close()

def tool_cek_suhu_tertinggi(limit: int = 3):
    """ambil n sumber dengan suhu tertinggi."""
    conn = db.get_agent_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
        SELECT sumber, suhu, waktu
        FROM industrial_data
        WHERE suhu IS NOT NULL
        ORDER BY suhu DESC
        LIMIT %s
        """,(limit,))
        rows = cur.fetchall()
        cur.close()

        if not rows:
            return "belum ada data suhu tersimpan"
        teks = f"Top {limit} suhu tertinggi:\n"
        for sumber, suhu, waktu in rows:
            teks += f"- {sumber}: {suhu}C ({waktu})\n"
        return teks
    except Exception as e:
        return f"error {e}"
    finally:
        conn.close()




    

TOOLS = [


    {   "name": "tool_cek_semua_mesin",
        "function": tool_cek_semua_mesin,
        "description": "ambil data terbaru per sumber industri (mqtt,plc,opcua).gunakan untuk melihat kondisi mesin terkini",
        "parameters": {},
         "required": [] },

    {   "name": "tool_cek_suhu_tertinggi",
        "function": tool_cek_suhu_tertinggi,
        "description": "cari sumber industri dengan suhu tertinggi. gunakan untuk deteksi overheat",
        "parameters": {
            "limit": {
                "type": "integer",
                "description": "jumlsh sumber teratas yang di tampilkan .default 3"
            }
        },"required": []},
    {
        "name": "tool_get_batch",
        "function": tool_get_batch,
        "description": "Ambil data batch berdasarkan ID.",
        "parameters": {
            "batch_id": {
                "type": "string", 
                "description": "ID batch, contoh: B000001."
            }
        },
        "required": ["batch_id"]
    },
    {
        "name": "tool_get_problematic",
        "function": tool_get_problematic,
        "description": "Ambil semua batch bermasalah dengan reject di atas threshold.",
        "parameters": {
            "threshold": {
                "type": "integer", 
                "description": "Batas minimal reject."
            }
        },
        "required": []  # Kosong karena parameter threshold di fungsi punya default (= 20)


    },


    {
    "name": "tool_get_kpi",
    "function": tool_get_kpi,
    "description": "Ambil dan hitung KPI produksi keseluruhan (total batch, reject rate, dll).",
    "parameters": {},
    "required": []
   },
   {
    "name": "tool_analyze_rejects",
    "function": tool_analyze_rejects,
    "description": "Gunakan ini untuk menganalisis kategori reject apa yang paling sering terjadi dan total unitnya.",
    "parameters": {},
    "required": []
   },

   {
    "name":"tool_generate_report",
    "function": tool_generate_report,
    "description":"membuat laporan otomatis dan di simpan di file yang telah ditentukan.",
    "parameters":{
        "report_content": {
            "type":"string",
            "description":"isi lengkap laporan yang akan di simpan"
        }
    },
    "required": ["report_content"]},

    {"name":"tool_send_notification",
     "function":tool_send_notification,
     "description":"mengirim atau pesanke orang lain",
     "parameters":{
         "penerima":{
             "type": "string",
             "description": "nama atau alamat email penerima"
         },

         "pesan":{
             "type": "string",
             "description": "isi pesan atau laporan yang mau di kirim "}
     },
     "required":["penerima","pesan"]},


    {"name":"tool_get_avg_reject",
     "function": tool_get_avg_reject,
     "description":"di gunakan untuk menghitung rata_rata reject",
     "parameters":{},
     "required": []
    },

    {
        "name": "tool_hapus_batch",
        "function": tool_hapus_batch,
        "description": "menghapus data batch dari database, hanya gunakan jika user meminta hapus",
        "parameters": {
            "batch_id": {
                "type": "string",
                "description": "id batch yang akan di hapus"
            }
        },
        "required": ["batch_id"]
    },

    {"name": "tool_kirim_notifikasi",
     "function": tool_kirim_notifikasi,
     "description": "mengirim pesan atau notifikasi ke atasan/bos",
     "parameters":{
         "pesan": {
             "type": "string",
             "description": "isi pesan notifikasi yang akan di kirim"
         }
     },"required":["pesan"]},


     {
             "name": "tool_input_material",
             "function": tool_input_material,
             "description": "Memasukkan data material yang digunakan ke sistem.",
             "parameters": {
                 "batch_id": {"type": "string", "description": "ID batch"},
                 "material": {"type": "string", "description": "Nama material"},
                 "qty": {"type": "string", "description": "Jumlah material"}
             },
             "required": ["batch_id", "material", "qty"]
         }
     
]
