import os
from google import genai
import PIL.Image

from config import get_secret 


api_key = get_secret("GEMINI_API_KEY")

# 1. Bikin client Gemini
client = genai.Client(api_key=api_key)

# 3. Buka gambarnya
img = PIL.Image.open('images/test_gambar.jpg')

print("Mengirim gambar ke Gemini, tunggu sebentar...")

# 4. Kirim ke AI
response = client.models.generate_content(
    model="gemini-2.5-flash", 
    contents=["Tolong jelaskan gambar ini secara detail. Apakah ada yang aneh atau cacat?", img]
)

# 5. Print hasilnya
print("\n--- HASIL ANALISIS AI ---")
print(response.text)