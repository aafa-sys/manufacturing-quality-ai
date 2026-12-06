import cv2
img = cv2.imread('images/test_gambar.jpg')

if img is None:
    print("gambar tidak ketemu")
    exit()

img_gray = cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)

cv2.imwrite('images/hasil_grayscale.jpg', img_gray)

print("berhasil cek folder images")