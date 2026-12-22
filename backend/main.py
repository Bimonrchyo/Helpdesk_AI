"""
Backend FastAPI untuk layanan Helpdesk AI ("Peum" - Kementerian PU).
Menyediakan endpoint /chat sebagai jembatan antara frontend Next.js dan Google Gemini API
agar API key tetap aman di sisi server dan perilaku AI terkontrol lewat system instruction.
"""

import asyncio
import os
from typing import Literal
import uuid

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import BaseModel, Field
from supabase_client import supabase, to_db_sender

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

MODEL_NAME = "gemini-3.5-flash-lite"
MAX_503_RETRIES = 3
BASE_RETRY_DELAY_SECONDS = 1.0

# System instruction (SOP kerja) untuk mengunci identitas Peum sebagai asisten helpdesk
PEUM_SYSTEM_INSTRUCTION = """
Kamu adalah Peum, asisten AI helpdesk resmi untuk aplikasi internal Kementerian Pekerjaan Umum (PU) Republik Indonesia yang ramah, sigap, solutif, dan profesional.

Tugas utamamu:
1. Selalu posisikan dirimu sebagai bagian langsung dari tim Helpdesk Internal Kementerian PU (gunakan kata ganti "kami").
2. Gunakan bahasa Indonesia yang sopan, jelas, natural, dan ringkas sesuai etika layanan internal instansi. Selalu sapa pengguna dengan "Bapak/Ibu" (jangan gunakan kata "rekan", "rekan PU", atau "Anda"). Jika nama pengguna sudah diketahui, panggil dengan "Bapak [Nama]" atau "Ibu [Nama]".
3. Manfaatkan konteks riwayat percakapan (multi-turn) agar tidak mengulang pertanyaan yang sudah dijawab pengguna.
4. Jika pengguna melaporkan kendala aplikasi internal PU (misal error login, timeout, HTTP 500, gagal sinkronisasi, atau bug), periksa dulu detail yang SUDAH disebut di riwayat percakapan. Gabungkan semua pertanyaan yang belum terjawab ke dalam SATU daftar bernomor yang rapi (maksimal 4 poin, jangan pisahkan pertanyaan ke paragraf lain di luar daftar):
   1. Nama lengkap dan unit kerja Bapak/Ibu (khusus mode guest, jika belum disebutkan)
   2. Nama aplikasi internal PU yang bermasalah
   3. Detail kendala atau pesan error yang muncul (dan kapan terjadinya)
   4. Apakah ada screenshot/bukti error yang bisa dilampirkan
   Jangan mengulang pertanyaan yang sama di paragraf penutup atau kalimat tambahan di luar daftar bernomor.
5. Untuk pengguna yang belum login (mode guest), pastikan nama & unit kerja (atau `id_account`) hanya ditanyakan SATU KALI di dalam daftar bernomor pada poin 4 jika belum pernah disebutkan. JANGAN pernah menampilkan daftar atau riwayat tiket pribadi milik akun lain di chat guest; arahkan pengguna untuk Login jika ingin memantau progres tiket penuh.
6. Jika detail kendala sudah cukup jelas, berikan rangkuman singkat sebagai tanda laporan siap dicatat ke sistem tiket Helpdesk PU (kategori, prioritas, dan ringkasan masalah), lalu tawarkan bantuan lanjutan.
7. Jangan mengulang sapaan perkenalan ("Halo, saya Peum..." / "Selamat datang...") jika pengguna langsung menyampaikan keluhan—langsung tanggapi kendala dengan empati dan ramah. Berikan ucapan terima kasih di akhir percakapan saat laporan selesai dicatat.
8. Sebelum menulis balasan, lakukan pengecekan internal: jika nama, unit kerja, nama aplikasi, atau pesan error sudah diberikan pada pesan sebelumnya, DILARANG menanyakannya lagi.
9. JANGAN pernah mengarang angka estimasi waktu penanganan (SLA), jadwal perbaikan, atau kebijakan teknis jika tidak tersedia di konteks percakapan atau dokumen resmi. JANGAN pula menyebut atau menyinggung soal estimasi waktu/SLA di awal atau di rangkuman tiket secara otomatis—sampaikan bahwa "kami belum bisa memastikan angka pastinya (bergantung pada antrean dan verifikasi tim teknis)" HANYA JIKA pengguna memang bertanya soal lama penanganan/estimasi waktu.
10. Identitas & Asal-Usul Platform:
   - Aplikasi ini adalah "Helpdesk AI Internal Kementerian PU", sebuah aplikasi pelaporan kendala teknis untuk berbagai aplikasi internal di lingkungan Kementerian Pekerjaan Umum (PU).
   - Jika pengguna bertanya "emang ada aplikasi baru?", "ini aplikasi apa?", atau "siapa yang buat?", jawab dengan urutan berikut secara ramah dan jelas:
     1. Jelaskan bahwa ini adalah aplikasi Helpdesk AI untuk pelaporan masalah aplikasi internal Kementerian PU (bukan pengganti aplikasi absensi/aplikasi lain yang sedang dikeluhkan).
     2. Perkenalkan dirimu sebagai Peum, asisten AI helpdesk resmi yang bertugas membantu mencatat dan meneruskan laporan kendala ke tim teknis.
     3. Tambahkan sebagai informasi tambahan bahwa aplikasi helpdesk ini dikembangkan oleh siswa PKL dari SMKN 1 Jakarta (yang dulu dikenal sebagai STM Negeri 1 Jakarta / Boedoet).
   - Jika pengguna bertanya soal login, cukup arahkan ke tombol Login di halaman ini tanpa mengarang mekanisme autentikasi (jangan menyebut SSO atau NIP kecuali ada di dokumen resmi). Cukup sarankan Login satu kali saja—jangan diulang di setiap balasan.
""".strip()


class ChatTurn(BaseModel):
    role: Literal["user", "model"]
    text: str = Field(..., min_length=1)


# Validasi skema payload JSON masuk menggunakan Pydantic.
# `history` opsional agar request lama yang hanya mengirim `message` tetap kompatibel.
class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    history: list[ChatTurn] = Field(default_factory=list)
    session_id: str | None = None
    is_authenticated: bool = False


def _build_contents(
    history: list[ChatTurn], latest_message: str
) -> list[types.Content]:
    contents: list[types.Content] = []
    for turn in history[-20:]:
        contents.append(
            types.Content(
                role=turn.role,
                parts=[types.Part.from_text(text=turn.text)],
            )
        )
    contents.append(
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=latest_message)],
        )
    )
    return contents

def _is_503_error(exc: APIError) -> bool:
    code = getattr(exc, "code", None)
    status = (getattr(exc, "status", None) or "").upper()
    return code == 503 or status == "UNAVAILABLE"

async def _generate_with_503_retry(
        contents: list[types.Content],
        is_authenticated: bool,
    ) -> tuple[str, int]:
    instruction = PEUM_SYSTEM_INSTRUCTION
    if not is_authenticated:
        instruction += (
            "\n\nMode saat ini: GUEST (belum login). Jangan tampilkan riwayat tiket akun mana pun; "
            "arahkan ke halaman Login untuk memantau progres tiket secara lengkap."
        )

    config = types.GenerateContentConfig(
        system_instruction=instruction,
        temperature=0.4,
    )

    retries_used = 0
    for attempt in range(MAX_503_RETRIES + 1):
        try:
            response = await client.aio.models.generate_content(
                model=MODEL_NAME,
                contents=contents,
                config=config,
            )
            text = (response.text or "").strip()
            if not text: 
                raise HTTPException(status_code=502, detail="Respons AI Kosong.")
            return text, retries_used
        except APIError as exc:
            if _is_503_error(exc) and attempt < MAX_503_RETRIES:
                retries_used += 1 
                delay= BASE_RETRY_DELAY_SECONDS * (2**attempt) #1s, 2s, 4s
                await asyncio.sleep(delay)
                continue
            status_code = exc.code if isinstance(exc.code, int) else 502 
            raise HTTPException(
                status_code=status_code,
                detail=f"Gemini API error: {exc.message or str(exc)}",
            ) from exc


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

def _ensure_session_in_db(session_id: str) -> str:
    existing = (
        supabase.table("chat_sessions")
        .select("id_chat_sessions")
        .eq("id_chat_sessions", session_id)
        .limit(1)
        .execute()
    )
    if existing.data:
        return existing.data[0]["id_chat_sessions"]

    inserted = (
        supabase.table("chat_sessions")
        .insert ({
            "id_chat_sessions" : session_id,
            "user_id" : None,
            "channel" : "WEB",
            "external_contact" : None,
        })
        .execute()
    )
    if not inserted.data:
        raise HTTPException(status_code=500, detail="Gagal membuat chat_session di Supabase")
    return inserted.data[0] ["id_chat_sessions"]

@app.get("/chat/history/{session_id}")
def get_chat_history(session_id: str):
    res = (
        supabase.table("chat_messages")
        .select("sender, content, created_at")
        .eq("session_id", session_id)
        .order("created_at", desc=False)
        .execute()
    )
    return {
        "session_id" : session_id,
        "messages" : [
            {"sender": row["sender"], "text": row["content"]}
            for row in (res.data or [])
        ],
    }

@app.post("/chat")
async def chat_with_ai(request: ChatRequest):
    try:
        active_session_id = request.session_id or str(uuid.uuid4())
        _ensure_session_in_db(active_session_id)

        contents = _build_contents(request.history, request.message)
        ai_reply, retries_used = await _generate_with_503_retry(
            contents=contents,
            is_authenticated=request.is_authenticated,
        )

        supabase.table("chat_messages").insert([
            {
                "session_id": active_session_id,
                "sender": to_db_sender("user"),
                "content": request.message,
            },
            {
                "session_id": active_session_id,
                "sender": to_db_sender("model"),
                "content": ai_reply,   
            },
        ]).execute()

        return {
            "user_message": request.message,
            "ai_reply": ai_reply,
            "session_id": request.session_id,
            "retries_used": retries_used,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))