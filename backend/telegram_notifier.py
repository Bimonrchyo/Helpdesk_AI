import os 
import httpx
from google import genai
from google.genai import types

async def _build_ai_pic_brief(
        ticket_row: dict,
        pelapor: str,
        unit: str,
) -> str | None:
    if os.getenv("TELEGRAM_AI_AGENT_ENABLED", "false").lower() != "true":
        return None
    if not os.getenv("GEMINI_API_KEY"):
        return None

    prompt = (
        "Kamu adalah asisten AI internal Helpdesk PU untuk PIC teknis. "
        "Buat maksimal 2 kalimat singkat: (1) inti masalah & dampak, "
        "(2) 1 saran langkah pengecekan awal. Jangan mengarang SLA.\n"
        f"Pelapor: {pelapor} ({unit})\n"
        f"Kategori: {ticket_row.get('issue_category')}\n"
        f"Prioritas: {ticket_row.get('priority')}\n"
        f"Ringkasan: {ticket_row.get('summary')}"
    )
    try:
        client = genai.Client()
        model_name = os.getenv("GEMINI_MODEL_NAME", "gemini-3.5-flash-lite")
        resp = await client.aio.models.generate_content(
            model = model_name,
            contents = prompt,
            config = types.GenerateContentConfig(temperature=0.2),
        )
        text = (resp.text or "").strip()
        return text or None
    except Exception:
        return None

async def notify_pic_telegram(
        ticket_row: dict,
        user_profile: dict | None = None,
        session_id: str | None = None,
) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_PIC_CHAT_ID")
    if not token or not chat_id:
        return

    profile = user_profile or {}
    pelapor = (profile.get("nama_lengkap") or "").strip() or "Guest / Belum Terdata"
    unit = (profile.get("unit_kerja") or "").strip() or "-"

    ticket_code = ticket_row.get("ticket_code", "-")
    category = ticket_row.get("issue_category", "-")
    priority = ticket_row.get("priority", "-")
    status = ticket_row.get("status", "-")
    summary = (ticket_row.get("summary") or "").strip() or "-"

    ai_brief = await _build_ai_pic_brief(ticket_row, pelapor, unit)

    lines = [
        "🚨 *Laporan Tiket Baru - Helpdesk PU (Peum)*",
        f"• Kode: `{ticket_code}`",
        f"• Pelapor: {pelapor}",
        f"• Unit Kerja: {unit}",
        f"• Kategori: {category}",
        f"• Prioritas: {priority}",
        f"• Status: {status}",
        f"• Ringkasan: {summary}",
    ]
    if session_id: 
        lines.append(f"• Session: `{session_id}`")
    if ai_brief:
        lines.append(f"• Briefing AI: {ai_brief}")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id" : chat_id,
        "text": "\n".join(lines),
        "parse_mode": "Markdown",
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client_http:
            resp = await client_http.post(url, json=payload)
            resp.raise_for_status()
    except Exception as exc:
        # Jangan gagalkan response /chat jika Telegram sedang bermasalah
        print(f"[telegram_notifier] Gagal kirim notif ticket {ticket_code}: {exc}")