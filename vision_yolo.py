from ultralytics import YOLO

model = YOLO('yolov8n.pt')
results = model('images/test_gambar.jpg')
results[0].save('images/hasil_yolo.jpg')
print("sukses, cek folder images/hasil_yolo.jpg")