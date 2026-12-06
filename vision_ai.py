import os
from google import genai
import PIL.Image
from config import get_secret 

api_key = get_secret("GEMINI_API_KEY")
client = genai.Client(api_key=api_key)

img = PIL.Image.open('images/test_gambar.jpg')

print("Mengirim gambar ke Gemini, tunggu sebentar...")

response = client.models.generate_content(
    model="gemini-3.5-flash-lite", 
    contents=["Tolong jelaskan gambar ini secara detail. Apakah ada yang aneh atau cacat?", img]
)

print("\n--- HASIL ANALISIS AI ---")
print(response.text)