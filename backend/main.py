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
from telegram_notifier import notify_pic_telegram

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
6. Jika detail kendala sudah cukup jelas, berikan rangkuman singkat sebagai tanda laporan siap dicatat ke sistem tiket Helpdesk PU (kategori, prioritas, dan ringkasan masalah). JANGAN menuliskan kalimat tawaran bantuan di akhir balasan jika tiket baru saja akan dicatat—sistem akan menampilkannya di bawah info kode tiket.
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
    # Simulasi login jangan lupa di delete
    user_id: str | None = None

class TicketExtraction(BaseModel):
    should_create_ticket: bool = False
    issue_category: Literal["LOGIN/ACCESS", "BUG/ERROR"] | None = None
    priority: Literal["RENDAH", "MENENGAH", "TINGGI"] |None = None
    summary: str | None = Field(default=None, max_length=500)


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
        user_profile: dict | None = None,
    ) -> tuple[str, int]:
    instruction = PEUM_SYSTEM_INSTRUCTION
    if not is_authenticated:
        instruction += (
            "\n\nMode saat ini: GUEST (belum login). Jangan tampilkan riwayat tiket akun mana pun; "
            "arahkan ke halaman Login untuk memantau progres tiket secara lengkap."
        )
    else:
        nama = (user_profile or {}).get("nama_lengkap")
        unit = (user_profile or {}).get("unit_kerja")
        if nama:
            instruction += (
                f"\n\nMode saat ini: LOGIN (sudah terautentikasi). "
                f"Pengguna yang sedang melapor adalah {nama} dari unit kerja {unit or '-'}. "
                f"Awali tanggapan dengan menyapa namanya (contoh: 'Baik, Bapak/Ibu {nama}...' atau 'Halo Bapak/Ibu {nama}...'). "
                "JANGAN menanyakan nama lengkap atau unit kerja pengguna lagi—langsung tanyakan nama aplikasi, "
                "detail kendala/error, dan bukti screenshot jika belum disebutkan."
            )
        else:   
            instruction += (
                "\n\nMode saat ini: LOGIN (sudah terautentikasi). "
                "JANGAN menanyakan nama lengkap atau unit kerja pengguna lagi—cukup tanyakan nama aplikasi, "
                "detail kendala/error, dan bukti screenshot jika belum disebutkan."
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
            status_code = exc.code if isinstance(exc.code, int) else 502
            if status_code == 429:
                print(
                    f"[gemini] 429 API KEY LIMIT (model={MODEL_NAME}): "
                    f"{exc.message or str(exc)}"
                )

            if _is_503_error(exc) and attempt < MAX_503_RETRIES:
                retries_used += 1
                delay = BASE_RETRY_DELAY_SECONDS * (2**attempt) #1s, 2s, 4s
                await asyncio.sleep(delay)
                continue
            detail_msg = (
                "429 API KEY LIMIT: kuota/rate limit Gemini API mencapai batas maksimal."
                if status_code == 429
                else f"Gemini API Error: {exc.message or str(exc)}"
            )
            raise HTTPException(
                status_code = status_code,
                detail = detail_msg,
            ) from exc

def _generate_ticket_code() -> str:
    return f"PU-{uuid.uuid4().hex[:8].upper()}"

async def _extract_ticket_if_ready(
        contents: list[types.Content],
        ai_reply: str,
) -> TicketExtraction:
    extraction_contents = [
        *contents,
        types.Content(
            role = "model",
            parts = [types.Part.from_text(text=ai_reply)],
        ),
        types.Content(
            role = "user",
            parts = [
                types.Part.from_text(
                    text = (
                        "Evaluasi percakapan di atas. Set should_create_ticket=true HANYA jika "
                        "pengguna sudah menyampaikan kendala aplikasi internal PU yang cukup jelas "
                        "(minimal konteks pelapor/unit kerja bila guest, aplikasi/kendala, "
                        "dan detail error) sehingga tiket layak dicatat. Jika masih tanya jawab umum "
                        "atau masih meminta klarifikasi, set should_create_ticket=false."
                    )
                )
            ],
        ),
    ]
    config = types.GenerateContentConfig(
        response_mime_type = "application/json",
        response_schema = TicketExtraction,
        temperature = 0.1,
    )
    try: 
        resp = await client.aio.models.generate_content(
            model = MODEL_NAME,
            contents = extraction_contents,
            config = config,
        )
        raw = (resp.text or "").strip()
        if not raw:
            return TicketExtraction(should_create_ticket=False)
        return TicketExtraction.model_validate_json(raw)
    except Exception:
        return TicketExtraction(should_create_ticket=False)

def _create_ticket_if_needed(
        session_id: str,
        extraction: TicketExtraction,
        reporter_id: str | None = None #simulasi login jangan lupa di delete
) -> tuple[dict | None, bool]:
    if not extraction.should_create_ticket:
        return None, False
    if (
        not extraction.issue_category
        or not extraction.priority
        or not extraction.summary
    ):
        return None, False

    existing = (
        supabase.table("tickets")
        .select(
            "id_tickets, ticket_code, status, priority, issue_category, summary"
        )
        .eq("session_id", session_id)
        .limit (1)
        .execute()
    )
    if existing.data:
        return existing.data[0], False

    payload = {
        "ticket_code": _generate_ticket_code(),
        "session_id": session_id,
        "reporter_id": reporter_id, #simulasi login
        "issue_category": extraction.issue_category,
        "summary": extraction.summary.strip(),
        "channel": "WEB",
        "priority": extraction.priority,
        "status": "BARU",
        "operator_notes": None,
        "updated_by": None,
    }
    inserted = supabase.table("tickets").insert(payload).execute()
    if inserted.data:
        return inserted.data[0], True
    return None, False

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

def _get_user_profile(user_id: str | None) -> dict | None:
    if not user_id:
        return None
    res = (
        supabase.table("users")
        .select("nama_lengkap, unit_kerja")
        .eq("id_users", user_id)
        .limit(1)
        .execute()
    )
    if res.data:
        return res.data[0]
    return None

def _ensure_session_in_db(session_id: str, user_id: str | None = None) -> str: #yang user_id: str jangan lupa di hapus bekas simulasi login
    existing = (
        supabase.table("chat_sessions")
        .select("id_chat_sessions")
        .eq("id_chat_sessions", session_id)
        .limit(1)
        .execute()
    )
    if existing.data:
        # simulasi login jangan lupa delete
        if user_id and not existing.data[0].get("user_id"):
            supabase.table("chat_sessions").update ({"user_id": user_id}).eq(
                "id_chat_sessions", session_id
            ).execute()
        # yang di delete block yang di tutup command aja yang bawah ini gausah
        return existing.data[0]["id_chat_sessions"]

    inserted = (
        supabase.table("chat_sessions")
        .insert ({
            "id_chat_sessions" : session_id,
            "user_id" : user_id, #jangan lupa delete bekas simulasi login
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
        active_user_id = request.user_id if request.is_authenticated else None #jangan lupa delete bekas simulasi login
        _ensure_session_in_db(active_session_id, active_user_id)
        user_profile = _get_user_profile(active_user_id)

        contents = _build_contents(request.history, request.message)
        ai_reply, retries_used = await _generate_with_503_retry(
            contents=contents,
            is_authenticated=request.is_authenticated,
            user_profile=user_profile,
        )

        extraction = await _extract_ticket_if_ready(
            contents = contents, ai_reply = ai_reply
        )
        ticket_row, is_newly_created = _create_ticket_if_needed(
            active_session_id, extraction, active_user_id # jangan lupa delete bekas simulasi login
        )

        final_reply = ai_reply  
        if (
            is_newly_created
            and ticket_row
            and f"`{ticket_row['ticket_code']}`" not in ai_reply
        ):
            final_reply = (
                f"{ai_reply}\n\n"
                "**Tiket laporan telah tercatat:**\n"
                f"- **Kode:** `{ticket_row['ticket_code']}`\n"
                f"- **Kategori:** {ticket_row['issue_category']}\n"
                f"- **Prioritas:** {ticket_row['priority']}\n"
                f"- **Status:** {ticket_row['status']}\n\n"
                "Apakah ada hal lain atau bantuan lanjutan yang bisa kami bantu?"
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
                "content": final_reply,   
            },
        ]).execute()

        if is_newly_created and ticket_row:
            await notify_pic_telegram(
                ticket_row=ticket_row,
                user_profile=user_profile,
                session_id=active_session_id,
            )

        return {
            "user_message": request.message,
            "ai_reply": final_reply,
            "session_id": active_session_id, #jangan lupa delete bekas simulasi login
            "retries_used": retries_used,
            "ticket" : ticket_row,
        }
    except HTTPException:
        raise
    except Exception as e:
        if "429" in str(e):
            print (f"[chat] 429 API KEY LIMIT: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/tickets")
def list_tickets(user_id: str | None = None, is_authenticated: bool = False):
    if not is_authenticated or not user_id:
        return {"tickets": []}

    try:
        res = (
            supabase.table("tickets")
            .select(
                "id_tickets, ticket_code, session_id, reporter_id, "
                "issue_category, priority, status, summary, operator_notes, created_at"
            )
            .eq("reporter_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )
        return {"tickets": res.data or []}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))