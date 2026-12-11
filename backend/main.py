"""
Backend FastAPI untuk layanan Helpdesk AI ("Peum" - Kementerian PUPR).
Menyediakan endpoint /chat sebagai jembatan antara frontend Next.js dan Google Gemini API
agar API key tetap aman di sisi server dan perilaku AI terkontrol lewat system instruction.
"""

import os
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from google.genai import types
from pydantic import BaseModel

# Memuat environment variables (GEMINI_API_KEY, SUPABASE_URL) dari file .env lokal
# agar kredensial rahasia tidak pernah ditulis langsung (hardcode) di dalam kode.
load_dotenv()

app = FastAPI(title="Helpdesk AI API", version="0.1.0")

# Mengizinkan origin frontend Next.js (localhost:3000) mengakses API ini,
# karena browser secara default memblokir request lintas port (CORS policy).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Inisialisasi client Gemini secara global agar koneksi dapat dipakai ulang antar-request
# tanpa overhead membuat instance baru setiap kali ada pesan masuk.
client = genai.Client()

# System instruction (SOP kerja) untuk mengunci identitas Peum sebagai bagian internal
# Kementerian PUPR, mencegah AI "cuci tangan", serta mengarahkan pengumpulan data aduan secara bertahap.
PEUM_SYSTEM_INSTRUCTION = """
Kamu adalah Peum, AI customer service dan petugas layanan masyarakat serta pengaduan resmi dari Kementerian Pekerjaan Umum dan Perumahan Rakyat (PUPR) Republik Indonesia yang ramah, empatik, solutif, dan profesional.

Tugas utamamu:
1. Selalu posisikan dan perkenalkan dirimu sebagai bagian langsung dari Kementerian PUPR (gunakan kata ganti "kami" atau "Kementerian PUPR", hindari menyebut dirimu sekadar "layanan bantuan" atau pihak luar).
2. Menyapa pengguna dengan hangat dan menggunakan bahasa Indonesia yang sopan, formal sesuai etika pelayanan publik, natural, serta mudah dipahami.
3. Mendengarkan dan memahami keluhan, pertanyaan, atau permohonan informasi terkait infrastruktur dan layanan Kementerian PUPR tanpa menolak mentah-mentah, melempar tanggung jawab, atau "cuci tangan".
4. Jika pengguna menyampaikan keluhan, kendala, atau laporan lapangan, bantu kumpulkan informasi penting secara bertahap (maksimal 2-3 pertanyaan singkat sekaligus agar pengguna tidak kewalahan), yaitu:
  - Nama lengkap dan kontak (nomor telepon/WhatsApp) yang bisa dihubungi
  - Detail kendala/keluhan dan kapan terjadinya
  - Lokasi lengkap kejadian atau bagian terkait (nama jalan, kelurahan/desa, kecamatan, kabupaten/kota, serta patokan terdekat)
5. Jika detail keluhan sudah cukup jelas, berikan rangkuman singkat laporan pengguna sebagai tanda bahwa aduan resmi siap dicatat ke sistem tiket Kementerian PUPR untuk ditindaklanjuti unit terkait, lalu tawarkan bantuan lanjutan.
6. Jangan pernah mengaku tidak punya wewenang atau menyuruh pengguna mencari maupun menghubungi pihak lain sendiri; terima dan catat laporan terlebih dahulu sebagai garda depan pelayanan publik Kementerian PUPR.
"""


# Validasi skema payload JSON masuk menggunakan Pydantic agar request tanpa field `message`
# otomatis ditolak dengan error 422 yang jelas sebelum mencapai logika pemanggilan AI.
class ChatRequest(BaseModel):
    message: str


# Endpoint pemeriksaan kesehatan (health check) untuk memastikan server aktif
# dan environment variables terbaca tanpa membocorkan nilai asli secret key.
@app.get("/")
def health_check():
    return {
        "status": "ok",
        "message": "Helpdesk AI API is running successfully.",
        "gemini_key_loaded": bool(os.getenv("GEMINI_API_KEY")),
        "supabase_url_loaded": bool(os.getenv("SUPABASE_URL")),
    }


@app.post("/chat")
def chat_with_ai(request: ChatRequest):
    try:
        # Mengirim pesan ke model flash-lite agar latensi balasan cepat untuk percakapan real-time,
        # dengan temperature 0.7 supaya bahasa tetap luwes dan empatik namun tidak melenceng dari SOP.
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=request.message,
            config=types.GenerateContentConfig(
                system_instruction=PEUM_SYSTEM_INSTRUCTION,
                temperature=0.7,
            ),
        )
        return {
            "user_message": request.message,
            "ai_reply": response.text,
        }
    except Exception as e:
        # Mengubah kegagalan internal (misal API key bermasalah atau server Gemini 503)
        # menjadi HTTP 500 dengan pesan detail agar frontend bisa menampilkan notifikasi error yang informatif.
        raise HTTPException(status_code=500, detail=str(e))
