import os
from typing import List, Dict, Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv

import faiss
import numpy as np

from .llm_client import chat_completions, create_embeddings, load_llm_settings
from .rag_index import load_index, search_similar


load_dotenv()

_llm_settings = load_llm_settings()

# За Nginx с префиксом /sunrise задайте FASTAPI_ROOT_PATH=/sunrise — корректные URL в /docs и OpenAPI.
_root_path = (os.getenv("FASTAPI_ROOT_PATH") or "").strip()
app = FastAPI(title="FAQ RAG Assistant", root_path=_root_path)

_cors_raw = (os.getenv("CORS_ORIGINS") or "*").strip()
if _cors_raw == "*":
    _cors_origins: List[str] = ["*"]
else:
    _cors_origins = [x.strip() for x in _cors_raw.split(",") if x.strip()]
# С allow_origins=["*"] нельзя credentials=true (браузеры); для API без cookie достаточно False.
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str
    top_k: int = 3


class ChatResponse(BaseModel):
    answer: str
    context: List[Dict[str, Any]]


INDEX_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "faiss_index.bin")
META_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "faqs_metadata.npy")

faiss_index, metadata = load_index(INDEX_PATH, META_PATH)


@app.get("/")
async def root():
    """Корень API: в браузере по / раньше был 404 — здесь подсказка по эндпоинтам."""
    return {
        "service": "FAQ RAG Assistant",
        "hint": "Интерактивная документация: GET /docs. Чат: POST /chat с JSON {\"message\": \"...\"}.",
        "endpoints": {
            "docs": "/docs",
            "redoc": "/redoc",
            "health": "/health",
            "chat": "POST /chat",
        },
    }


def embed_text(texts: List[str]) -> np.ndarray:
    vectors = create_embeddings(_llm_settings, texts)
    return np.array(vectors, dtype="float32")


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message is empty")

    query_vec = embed_text([req.message])
    similar_items = search_similar(faiss_index, metadata, query_vec, k=req.top_k)

    context_text = "\n\n".join(
        [f"Q: {item['question']}\nA: {item['answer']}" for item in similar_items]
    )

    system_prompt = (
        "Ты FAQ-ассистент компании. Отвечай кратко и по делу на русском языке. "
        "Используй предоставленный контекст с вопросами и ответами. "
        "НИКОГДА не придумывай информацию, если в контексте (базе знаний) нет нужной информации, скажи, что не уверен и предложи связаться с администрацией базы отдыха по указанному на сайте телефону."
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Вопрос пользователя: {req.message}\n\nКонтекст FAQ:\n{context_text}"},
    ]

    answer = chat_completions(_llm_settings, messages)

    return ChatResponse(answer=answer, context=similar_items)


@app.get("/health")
async def health():
    return {"status": "ok"}


