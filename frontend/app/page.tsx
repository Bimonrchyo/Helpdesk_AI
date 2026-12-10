"use client";
import {useState} from "react";

type Message = {
  sender: "user" | "ai";
  text: string;
};

export default function Home() {
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<Message[]>([
    { sender: "ai", text: "Halo! ada kendala atau pertanyaan yang bisa saya bantu?"},  ]);
  const [loading, setLoading] = useState(false);

  const sendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || loading) return;

    const userText = input;
    setMessages((prev) => [...prev, {sender: "user", text: userText}]);
    setInput("");
    setLoading(true);

    try{
      const res = await fetch("http://127.0.0.1:8000/chat", {
        method: "POST",
        headers: { "Content-Type" : "application/json"},
        body: JSON.stringify({message: userText}),
    });
    
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Gagal terhubung ke server");

    setMessages((prev) => [...prev, {sender: "ai", text: data.ai_reply}]);
  } catch (err:unknown){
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
                className={`max-w-[80%] whitespace-pre-wrap rounded-2xl px-4 py-2.5 text-sm ${
                  msg.sender === "user"
                    ? "bg-blue-600 text-white"
                    : "bg-zinc-800 text-zinc-100"
                }`}
              >
                {msg.text}
              </div>
            </div>
          ))}
          {loading && (
            <div className="text-xs italic text-zinc-400">AI sedang mengetik...</div>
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