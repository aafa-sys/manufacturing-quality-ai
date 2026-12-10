
import cv2
import numpy as np

# 1. Baca gambar
img = cv2.imread('images/test_gambar.jpg')

if img is None:
    print("Gambar tidak ketemu!")
    exit()

# 2. Ubah format warna dari BGR (standar OpenCV) ke HSV
# Kenapa HSV? Karena HSV lebih tahan terhadap perubahan cahaya/bayangan.
hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

# 3. Tentukan batas bawah dan batas atas warna yang mau dideteksi
# Contoh ini mendeteksi warna MERAH.
# (Catatan: Warna merah di HSV itu unik, ada di sudut 0 dan 180. 
# Untuk belajar, kita pakai range merah gelap/terang di sudut 0-10 dulu).
lower_bound = np.array([0, 120, 70])    # Batas Bawah (Hue, Saturation, Value)
upper_bound = np.array([10, 255, 255])  # Batas Atas

# 4. Bikin "Topeng" (Mask) menggunakan cv2.inRange
# Fungsi ini akan mengecek setiap pixel. Kalau warnanya masuk di antara lower & upper,
# dia akan diwarnai PUTIH (255). Kalau bukan, diwarnai HITAM (0).
mask = cv2.inRange(hsv, lower_bound, upper_bound)

# 5. Cari kontur dari si "Topeng" (Mask), BUKAN dari gambar asli
# cv2.RETR_EXTERNAL artinya cuma ambil bentuk paling luar.
# cv2.CHAIN_APPROX_SIMPLE artinya hemat memori dengan nyimpen titik sudut penting aja.
contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

# 6. Looping setiap kontur yang ketemu
jumlah_noda = 0
for contour in contours:
    # 7. Filter: Kalau areanya terlalu kecil (misal debu), abaikan.
    # Angka 500 ini bisa lu utak-atik (kalau nodanya kecil, turunin angkanya).
    if cv2.contourArea(contour) > 500:
        # 8. Ambil koordinat kotak (x, y, lebar, tinggi)
        x, y, w, h = cv2.boundingRect(contour)
        
        # 9. Gambar kotak hijau di gambar asli (img), bukan di mask
        # Warna (0, 255, 0) = Hijau. Ketebalan garis 2.
        cv2.rectangle(img, (x, y), (x+w, y+h), (0, 255, 0), 2)
        
        # 10. Tambahin teks "Noda" di atas kotaknya (Opsional, biar keren)
        cv2.putText(img, "Noda", (x, y-10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)
        
        jumlah_noda += 1

# 11. Simpan hasilnya
cv2.imwrite('images/hasil_warna.jpg', img)

# 12. Simpan juga mask-nya (buat lu liat bentuk topengnya)
cv2.imwrite('images/hasil_mask.jpg', mask)

print(f"Berhasil! Menemukan {jumlah_noda} noda warna.")
print("Cek folder images: 'hasil_warna.jpg' (gambar asli) dan 'hasil_mask.jpg' (topeng).")