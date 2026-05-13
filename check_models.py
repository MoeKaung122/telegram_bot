import os
from google import genai
from dotenv import load_dotenv

load_dotenv()
client = genai.Client(api_key=os.getenv('GEMINI_KEY'))

print("--- သင့် API Key နဲ့ တကယ်သုံးလို့ရတဲ့ Model စာရင်း ---")
try:
    for m in client.models.list():
        # m.name လို့ပဲ သုံးကြည့်ပါ (ဒါက models/gemini-1.5-flash ပုံစံမျိုး ထွက်လာပါလိမ့်မယ်)
        print(f"Model Name: {m.name}")
except Exception as e:
    print(f"❌ Error: {e}")