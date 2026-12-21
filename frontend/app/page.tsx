/**
 * Halaman utama antarmuka chat Peum (asisten layanan pengaduan virtual Kementerian PU).
 * Dibuat sebagai Client Component karena membutuhkan state interaktif untuk mengelola
 * riwayat percakapan, input pengguna, dan status loading secara real-time di browser.
 */
"use client";
import {useState} from "react";
import ReactMarkdown from "react-markdown";

type Message = {
  sender: "user" | "ai";
  text: string;
};

export default function Home() {
  const [input, setInput] = useState("");
  // Menyimpan riwayat chat di state lokal; diawali sapaan Peum agar pengguna langsung
  // memahami konteks layanan dan terdorong menyampaikan keluhannya.
  const [messages, setMessages] = useState<Message[]>([
    { sender: "ai", text: "Halo! Saya Peum, asisten AI Helpdesk untuk aplikasi internal Kementerian Pekerjaan Umum (PU). Ada kendala login, error, atau pertanyaan seputar aplikasi internal yang bisa kami bantu hari ini?"},  ]);
  // Mengunci tombol kirim saat request berlangsung untuk mencegah pengiriman ganda (double submit).
  const [loading, setLoading] = useState(false);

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

    try{
      const res = await fetch("http://127.0.0.1:8000/chat", {
        method: "POST",
        headers: { "Content-Type" : "application/json"},
        body: JSON.stringify({
          message: userText,
          history: historyPayload,
          is_authenticated: false,
        }),
    });
    
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Gagal terhubung ke server");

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
        {/* Header */}
        <div className="border-b border-zinc-800 px-6 py-4">
          <h1 className="text-lg font-semibold text-white">Helpdesk AI Assistant</h1>
          <p className="text-xs text-zinc-400">Powered by FastAPI & Gemini</p>
        </div>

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
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ketik keluhan atau pertanyaanmu..."
            className="flex-1 rounded-xl border border-zinc-700 bg-zinc-800 px-4 py-2.5 text-sm text-white placeholder-zinc-400 focus:border-blue-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={loading}
            className="rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:opacity-50"
          >
            Kirim
          </button>
        </form>
      </div>
    </main>
  );
}