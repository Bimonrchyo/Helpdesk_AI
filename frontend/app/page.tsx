/**
 * Halaman utama antarmuka chat Peum (asisten layanan pengaduan virtual Kementerian PU).
 * Dibuat sebagai Client Component karena membutuhkan state interaktif untuk mengelola
 * riwayat percakapan, input pengguna, dan status loading secara real-time di browser.
 */
"use client";
import {useEffect, useState} from "react";
import ReactMarkdown from "react-markdown";

type Message = {
  sender: "user" | "ai";
  text: string;
};
type ActiveTab = "chat" | "tickets";
type HistoryItem = {
  sender: "user" | "ai";
  text: string;
};

// SIMULASI LOGIN JANGAN LUPA DI DELETE
const TEST_USER_ID = "07ff0cc1-c398-4955-84f4-0ecd2d3737a2"

const SESSION_STORAGE_KEY = "peum_session_id";
const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

const INITIAL_MESSAGES: Message[] = [
  {
    sender: "ai",
    text: "Halo! Saya Peum, asisten AI Helpdesk untuk aplikasi internal Kementerian Pekerjaan Umum (PU). Ada kendala login, error, atau pertanyaan seputar aplikasi internal yang bisa kami bantu hari ini?"
  },
];

function readSavedSessionId(): string{
  if (typeof window === "undefined") return "";
  return window.localStorage.getItem(SESSION_STORAGE_KEY)?.trim() ?? "";
}

function writeSavedSessionId(id: string): void{
  if (typeof window === "undefined") return;
  window.localStorage.setItem(SESSION_STORAGE_KEY, id);
}

export default function Home() {
  const [input, setInput] = useState("");
  // Menyimpan riwayat chat di state lokal; diawali sapaan Peum agar pengguna langsung
  // memahami konteks layanan dan terdorong menyampaikan keluhannya.
  const [messages, setMessages] = useState<Message[]>(INITIAL_MESSAGES);  
  // Mengunci tombol kirim saat request berlangsung untuk mencegah pengiriman ganda (double submit).
  const [loading, setLoading] = useState(false);
  const [sessionId, setSessionId] = useState<string>("");
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [activeTab, setActiveTab] = useState<ActiveTab>("chat");

  const ensureSessionId = () => {
    if (sessionId) {
      writeSavedSessionId(sessionId);
    return sessionId;
  }

  const saved = readSavedSessionId();
  if (saved){
    writeSavedSessionId(saved);
    return saved;
  }

  const id = crypto.randomUUID();
    writeSavedSessionId(id);
    return id;
  };

  useEffect(() => {
    let cancelled = false;

    async function loadHistory(){
      const sid = ensureSessionId();
      if (!cancelled) {
        setSessionId(sid);
      }

      try {
        const res = await fetch (`${API_BASE_URL}/chat/history/${sid}`);
      if (!res.ok) return;

      const data: { session_id?: string; messages?: HistoryItem[]} =
        await res.json();
      if (cancelled) return;

      const activeSid = data.session_id || sid;
      writeSavedSessionId(activeSid);
      setSessionId(activeSid);

      if (Array.isArray(data.messages) && data.messages.length > 0) {
        const restored: Message[] = data.messages
          .filter((msg) => msg.sender === "user" || msg.sender === "ai")
          .map((msg) => ({
            sender: msg.sender,
            text: msg.text,
          }));
      if (restored.length > 0) {
        setMessages([...INITIAL_MESSAGES,...restored]);
          }
        }
      } catch {
        // Biarkan UI tetap tampil normal jika backend belum siap saat mount
      }
    }

    loadHistory();
    return() => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleToggleAuth = () => {
      const next = !isAuthenticated;
      setIsAuthenticated(next);
      if (next) {
        ensureSessionId();
      } else {
        setActiveTab("chat");
      }
    };

  const sendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || loading) return;

    const userText = input;
    // Optimistic UI update: langsung menampilkan pesan pengguna di layar tanpa menunggu
    // respons server selesai agar aplikasi terasa responsif.
    setMessages((prev) => [...prev, {sender: "user", text: userText}]);
    setInput("");
    setLoading(true);

    const historyPayload = messages
      .filter((msg) => !msg.text.startsWith("⚠️ Error:"))
      .slice(-20)
      .map((msg) => ({
        role : msg.sender === "ai" ? "model" : "user",
        text: msg.text,
      }));

    const activeSessionId = ensureSessionId();  

    try{
      const res = await fetch(`${API_BASE_URL}/chat`, {
        method: "POST",
        headers: { "Content-Type" : "application/json"},
        body: JSON.stringify({
          message: userText,
          history: historyPayload,
          session_id: activeSessionId || null,
          is_authenticated: isAuthenticated,
           // Jangan lupa di delete ini buat simulasi login
          user_id: isAuthenticated ? TEST_USER_ID : null,
        }),
    });
    
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Gagal terhubung ke server");

    const serverSessionId = data.session_id || activeSessionId;
    if (serverSessionId) {
      writeSavedSessionId(serverSessionId);
      setSessionId(serverSessionId);
    }

    setMessages((prev) => [...prev, {sender: "ai", text: data.ai_reply}]);
  } catch (err:unknown){
    // Menampilkan pesan error langsung sebagai bubble chat agar pengguna tetap mendapat umpan balik
    // yang jelas apabila backend mati atau API Gemini mengalami lonjakan beban (503).
    const errorMsg = err instanceof Error ? err.message : "Terjadi kesalahan jaringan";
    setMessages((prev) => [...prev, { sender: "ai", text:`⚠️ Error: ${errorMsg}`}]);
  } finally {
    setLoading(false);
  }
};

return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-zinc-950 p-4 text-zinc-100">
      <div className="flex h-[80vh] w-full max-w-2xl flex-col rounded-2xl border border-zinc-800 bg-zinc-900 shadow-xl">
        {/* Header & Navigasi */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 px-6 py-4">
          <div>
            <h1 className="text-lg font-semibold text-white ">Helpdesk AI Assistant</h1>
            <p className="text-xs text-zinc-400">
              Kementerian PU {isAuthenticated ? "Mode Login" : "Mode Guest"}
            </p>
          </div>

      <div className="flex items-center gap-2">
        {isAuthenticated ? (
          <>
            <div className="flex rounded-xl border border-zinc-700 bg-zinc-800 p-1 text-xs">
              <button
              type="button"
              onClick= {() => setActiveTab ("chat")}
              className={`rounded-lg px-3 py-1.5 font-medium transition ${
                activeTab === "chat"
                ? "bg-blue-600 text-white"
                : "text-zinc-300 hover:text-white"
              }`}
              >
                Chat Peum
              </button>
              <button
              type="button"
              onClick={() => setActiveTab("tickets")}
              className={`rounded-lg px-3 py-1.5 font-medium transition ${
                activeTab === "tickets"
                  ? "bg-blue-600 text-white"
                  : "text-zinc-300 hover:text-white"
              }`}
              >
                Pantau Ticket
              </button>
            </div>
            <button
            type="button"
            onClick={handleToggleAuth}  
            className="rounded-xl border border-zinc-700 px-3 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800 hover:text-white"
            >
              Logout
              </button>
            </>
        ) : (
          <button
          type="button"
          onClick={handleToggleAuth}
          className="rounded-xl bg-blue-600 px-4 py-2 text-xs font-medium text-white hover:bg-blue-500"
          >
            Login
            </button>
        )}
        </div>
        </div>
      
      {activeTab === "chat" ? (
        <>
        {/* Area Riwayat Chat */}
        <div className="flex-1 space-y-4 overflow-y-auto p-6">
          {messages.map((msg, index) => (
            <div
              key={index}
              className={`flex ${msg.sender === "user" ? "justify-end" : "justify-start"}`}
            >
              <div
                className={`max-w-[80%] rounded-2xl px-4 py-2.5 text-sm ${
                  msg.sender === "user"
                    ? "bg-blue-600 text-white"
                    : "bg-zinc-800 text-zinc-100"
                }`}
              >
                {/* Menggunakan ReactMarkdown khusus balasan AI agar poin bernomor dan teks tebal
                    terformat rapi tanpa celah keamanan XSS, sedangkan teks user tetap ditampilkan apa adanya. */}
                {msg.sender === "ai" ?(
                  <div className="space-y-2 leading-relaxed [&_strong]:font-semibold [&_strong]:text-white [&_ol]:list-decimal [&_ol]:pl-5 [&_ol]:space-y-1 [&_ul]:list-disc [&_ul]:pl-5 [&_ul]:space-y-1">
                  <ReactMarkdown>{msg.text}</ReactMarkdown>  
                  </div>
                ) : (
                  <p className="whitespace-pre-wrap">{msg.text}</p>
                )}
            </div>
            </div>
          ))}
          {loading && (
            <div className="text-xs italic text-zinc-400">Peum sedang memproses pesan Anda...</div>
          )}
        </div>

        {/* Form Input */}
        <form onSubmit={sendMessage} className="flex gap-2 border-t border-zinc-800 p-4">
          <textarea
          rows= {1}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              // panggil fungsi kirim pesan
              sendMessage(e);
            }
          }}
          placeholder="Ketik keluhan atau pertanyaanmu..."
          className="flex-1 resize-none rounded-xl bg-zinc-800 px-4 py-3 text-sm text-white outline-none focus:ring-2 focus:ring-blue-500 max-h-32 overflow-y-auto"
          />

          <button
            type="submit"
            disabled={loading}
            className="rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:opacity-50"
          >
            Kirim
          </button>
        </form>
      </>
    ) : (
      <div className="flex flex-1 flex-col items-center justify-center p-6 text-center">
        <div className="max-w-sm space-y-2 rounded-2xl border border-dashed border-zinc-700 bg-zinc-800/40 p-6">
          <h2 className="text-base font-semibold text-white">Pantau Tiket</h2>
          <p className="text-xs leading-relaxed text-zinc-400">
            Daftar dan progres tiket laporan anda akan tampil disini setelah integrasi Supabase selesai
          </p>
          <p className="pt-2 font-mono text-[10px] text-zinc-500">
            Session ID: {sessionId || "-"}
          </p>
        </div>
      </div>
    )}
      </div>
    </main>
  );
}