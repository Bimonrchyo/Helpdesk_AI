import os
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from pydantic import BaseModel

load_dotenv()

app = FastAPI(title="Helpdesk AI API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

client = genai.Client()


class ChatRequest(BaseModel):
    message: str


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
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=request.message,
        )
        return {
            "user_message": request.message,
            "ai_reply": response.text,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
