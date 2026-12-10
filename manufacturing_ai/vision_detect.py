import cv2
import numpy as np

# 1. Baca gambar
img = cv2.imread('images/test_gambar.jpg')

if img is None:
    print("Gambar tidak ketemu bos!")
    exit()

# 2. Ubah ke grayscale (hitam-putih)
gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

# 3. Kasih Blur (biar noise/debu halus hilang)
blur = cv2.GaussianBlur(gray, (5, 5), 0)

# 4. Deteksi Tepi (Canny)
edges = cv2.Canny(blur, 50, 150)

# 5. Cari Kontur (bentuk yang ketemu)
contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

# 6. Looping semua kontur yang ketemu
jumlah_objek = 0
for contour in contours:
    # Filter: Abaikan bentuk yang terlalu kecil (misal di bawah 100 pixel)
    if cv2.contourArea(contour) > 100:
        # Ambil koordinat x, y, width, height
        x, y, w, h = cv2.boundingRect(contour)
        
        # Gambar kotak hijau di gambar asli
        # Parameter: (gambar, titik_kiri_atas, titik_kanan_bawah, warna_BGR, ketebalan)
        cv2.rectangle(img, (x, y), (x+w, y+h), (0, 255, 0), 2)
        jumlah_objek += 1

# 7. Simpan hasil
cv2.imwrite('images/hasil_deteksi.jpg', img)
print(f"Berhasil! Menemukan {jumlah_objek} objek. Cek folder images.")

