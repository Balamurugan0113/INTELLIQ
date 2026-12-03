"""
INTELLIQ AI Help Desk Agent Server (hosted on instabox.sh).
Strictly grounded on live website information extracted from the INTELLIQ page,
with zero hardcoded/inbuilt Q&A answers.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from context_engine import build_grounded_context, load_snapshot, save_snapshot

load_dotenv()

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
OLLAMA_FALLBACK_MODEL = os.getenv("OLLAMA_FALLBACK_MODEL", "qwen2.5:1.5b")
LLM_BACKEND = os.getenv("LLM_BACKEND", "ollama").strip().lower()
LIVE_SITE_URL = os.getenv("LIVE_SITE_URL", "https://www.intelliq.co.in/?preview=true")
SNAPSHOT_FILE = os.getenv("SNAPSHOT_FILE", "/data/workspace/intelliq-ai/latest_page_snapshot.json")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")

LLM_SEMAPHORE = asyncio.Semaphore(2)


class ChatMessage(BaseModel):
    role: str
    text: str
    time: str | None = None


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list)
    user_profile: dict[str, Any] | None = None
    page_context: dict[str, Any] | None = None
    page_url: str | None = None


class ContextSyncRequest(BaseModel):
    page_context: dict[str, Any]


SYSTEM_INSTRUCTIONS = """You are INTELLIQ AI, the official help desk assistant on the INTELLIQ website (Department of AI & Data Science, INFO Institute of Engineering, Coimbatore), running live on instabox.sh.

STRICT RULES:
1. Answer ONLY using facts explicitly stated in the LIVE WEBPAGE CONTEXT below.
2. NEVER assume, extrapolate, or invent names, batch labels, dates, events, prizes, phone numbers, or URLs missing from the context. Note: Academic Coordinators (Principal, Dean, HOD) apply to the department across batches—do not attach a student batch year to them unless explicitly stated.
3. If the user asks about multiple items (e.g. "What events are listed?"), list ALL matching items concisely from the LIVE WEBPAGE CONTEXT along with any specific item asked about.
4. Format answers clearly with **bold** labels and clean bullet points ("- "). Keep replies concise and helpful.
5. If requested information is NOT in the LIVE WEBPAGE CONTEXT (such as a phone number or an unlisted event), state clearly that it is not listed on the website and suggest contacting intelliqassociation@gmail.com or using the Contact form.
"""


async def warm_ollama_model() -> None:
    """Keeps the primary Ollama model warm in memory at server boot."""
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            await client.post(
                f"{OLLAMA_URL}/api/generate",
                json={"model": OLLAMA_MODEL, "prompt": "", "keep_alive": "24h", "stream": False},
            )
    except Exception:
        pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    asyncio.create_task(warm_ollama_model())
    yield


app = FastAPI(title="INTELLIQ AI Agent (instabox.sh)", version="2.0.0", lifespan=lifespan)

raw_origins = os.getenv("CORS_ORIGINS", "*")
origins_list = [o.strip() for o in raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if raw_origins == "*" else origins_list,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def scrape_live_page_fallback(url: str) -> dict[str, Any]:
    """
    Dynamically renders and reads the live website with headless Chromium if
    a caller hits /api/chat without supplying page_context and no snapshot exists yet.
    """
    html = ""
    try:
        res = subprocess.run(
            ["chromium", "--headless", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=4000", "--dump-dom", url],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if res.returncode == 0 and res.stdout:
            html = res.stdout
    except Exception:
        pass

    if not html:
        return {"pageTitle": "INTELLIQ", "pageUrl": url, "sections": []}

    soup = BeautifulSoup(html, "html.parser")
    sections = []
    for sec_id, label in [
        ("home", "Hero"),
        ("about", "About INTELLIQ"),
        ("vision", "Vision & Mission"),
        ("events", "Events"),
        ("achievements", "Student Achievements"),
        ("members", "Members & Coordinators"),
        ("contact", "Contact & Campus Location"),
    ]:
        el = soup.find(id=sec_id)
        if el:
            sections.append({"id": sec_id, "title": label, "text": el.get_text(" ", strip=True), "links": []})

    footer = soup.find("footer")
    if footer:
        sections.append({"id": "footer", "title": "Footer", "text": footer.get_text(" ", strip=True), "links": []})

    return {
        "pageTitle": soup.title.string.strip() if soup.title and soup.title.string else "INTELLIQ",
        "pageUrl": url,
        "sections": sections,
    }


def _build_messages(
    question: str,
    history: list[ChatMessage],
    user_profile: dict[str, Any] | None,
    grounded_text: str,
) -> list[dict[str, str]]:
    profile_line = ""
    if user_profile and user_profile.get("name"):
        profile_line = f"Visitor Name: {user_profile.get('name')}"
        if user_profile.get("college"):
            profile_line += f" | College: {user_profile.get('college')}"

    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": (
                f"{SYSTEM_INSTRUCTIONS}\n"
                + (f"{profile_line}\n" if profile_line else "")
                + f"\n--- LIVE WEBPAGE CONTEXT START ---\n{grounded_text}\n--- LIVE WEBPAGE CONTEXT END ---"
            ),
        }
    ]

    # Include up to last 2 prior turns for lightweight follow-up context
    for msg in history[-2:]:
        role = "assistant" if msg.role == "bot" else "user"
        text = (msg.text or "").strip()[:320]
        if text:
            messages.append({"role": role, "content": text})

    messages.append({"role": "user", "content": question})
    return messages


async def call_ollama(messages: list[dict[str, str]], model: str) -> str:
    payload = {
        "model": model,
        "stream": False,
        "keep_alive": "24h",
        "options": {
            "temperature": 0.1,
            "num_ctx": 2560,
            "num_predict": 480,
        },
        "messages": messages,
    }
    async with httpx.AsyncClient(timeout=90.0) as client:
        resp = await client.post(f"{OLLAMA_URL}/api/chat", json=payload)
        resp.raise_for_status()
        data = resp.json()
        return (data.get("message") or {}).get("content", "").strip()


async def call_openai_compatible(
    url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
) -> str:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": messages, "temperature": 0.1, "max_tokens": 500}
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip()


async def call_gemini(messages: list[dict[str, str]]) -> str:
    system_msg = messages[0]["content"]
    contents = []
    for m in messages[1:]:
        contents.append({
            "role": "model" if m["role"] == "assistant" else "user",
            "parts": [{"text": m["content"]}],
        })
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    payload = {
        "system_instruction": {"parts": [{"text": system_msg}]},
        "contents": contents,
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 500},
    }
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()


async def generate_answer(messages: list[dict[str, str]]) -> tuple[str, str]:
    """Dispatches to configured cloud LLM if provided, else local Ollama on instabox.sh."""
    if LLM_BACKEND == "gemini" or GEMINI_API_KEY:
        try:
            if GEMINI_API_KEY:
                return await call_gemini(messages), f"gemini:{GEMINI_MODEL}"
        except Exception:
            pass

    if LLM_BACKEND == "groq" or GROQ_API_KEY:
        try:
            if GROQ_API_KEY:
                reply = await call_openai_compatible(
                    "https://api.groq.com/openai/v1/chat/completions",
                    GROQ_API_KEY,
                    GROQ_MODEL,
                    messages,
                )
                return reply, f"groq:{GROQ_MODEL}"
        except Exception:
            pass

    if LLM_BACKEND == "openai" or OPENAI_API_KEY:
        try:
            if OPENAI_API_KEY:
                reply = await call_openai_compatible(
                    "https://api.openai.com/v1/chat/completions",
                    OPENAI_API_KEY,
                    OPENAI_MODEL,
                    messages,
                )
                return reply, f"openai:{OPENAI_MODEL}"
        except Exception:
            pass

    # Default: Local Ollama LLM running directly on instabox.sh
    try:
        reply = await call_ollama(messages, OLLAMA_MODEL)
        return reply, f"ollama:{OLLAMA_MODEL}"
    except Exception:
        reply = await call_ollama(messages, OLLAMA_FALLBACK_MODEL)
        return reply, f"ollama:{OLLAMA_FALLBACK_MODEL}"


@app.api_route("/", methods=["GET", "HEAD", "OPTIONS"])
@app.api_route("/health", methods=["GET", "HEAD", "OPTIONS"])
@app.api_route("/api/health", methods=["GET", "HEAD", "OPTIONS"])
async def health():
    ollama_ok = False
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            r = await client.get(f"{OLLAMA_URL}/api/tags")
            ollama_ok = r.status_code == 200
    except Exception:
        ollama_ok = False

    return {
        "status": "ok",
        "service": "INTELLIQ AI Help Desk Agent",
        "host": "instabox.sh",
        "machine": "m_agrdz2xqha3rmzbcgsidhqbsbe",
        "backend": LLM_BACKEND,
        "model": OLLAMA_MODEL if not GEMINI_API_KEY else GEMINI_MODEL,
        "ollama_ready": ollama_ok,
    }


@app.post("/api/context")
async def sync_context(req: ContextSyncRequest):
    if req.page_context:
        save_snapshot(SNAPSHOT_FILE, req.page_context)
    return {"ok": True}


def _prepare_prompt_messages(req: ChatRequest) -> tuple[list[dict[str, str]], list[str]]:
    page_context = req.page_context
    if page_context and (page_context.get("sections") or page_context.get("events") or page_context.get("members")):
        save_snapshot(SNAPSHOT_FILE, page_context)
    else:
        page_context = load_snapshot(SNAPSHOT_FILE)
        if not page_context:
            target_url = req.page_url or LIVE_SITE_URL
            page_context = scrape_live_page_fallback(target_url)
            if page_context.get("sections"):
                save_snapshot(SNAPSHOT_FILE, page_context)

    grounded_text, grounded_sections = build_grounded_context(
        req.message,
        [m.model_dump() for m in req.history],
        page_context or {},
    )

    messages = _build_messages(
        req.message.strip(),
        req.history,
        req.user_profile,
        grounded_text,
    )
    return messages, grounded_sections


@app.post("/api/chat")
async def chat(req: ChatRequest):
    t0 = time.perf_counter()
    messages, grounded_sections = await asyncio.to_thread(_prepare_prompt_messages, req)

    async with LLM_SEMAPHORE:
        try:
            reply, used_model = await generate_answer(messages)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"AI engine unavailable on instabox.sh: {exc}")

    latency_ms = round((time.perf_counter() - t0) * 1000)
    return {
        "reply": reply,
        "model": used_model,
        "grounded_sections": grounded_sections,
        "latency_ms": latency_ms,
        "host": "instabox.sh",
    }


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest):
    """
    Streams NDJSON events so the UI renders live typing tokens and avoids
    reverse-proxy idle timeouts during multi-item CPU inference.
    """
    messages, grounded_sections = await asyncio.to_thread(_prepare_prompt_messages, req)

    async def event_stream():
        t0 = time.perf_counter()
        yield json.dumps({"type": "start", "grounded_sections": grounded_sections}) + "\n"

        # If a cloud key is explicitly configured, return its answer cleanly in stream format
        if LLM_BACKEND in ("gemini", "groq", "openai") or GEMINI_API_KEY or GROQ_API_KEY or OPENAI_API_KEY:
            async with LLM_SEMAPHORE:
                reply, used_model = await generate_answer(messages)
            yield json.dumps({"type": "delta", "content": reply}) + "\n"
            yield json.dumps({"type": "done", "model": used_model, "latency_ms": round((time.perf_counter() - t0) * 1000)}) + "\n"
            return

        payload = {
            "model": OLLAMA_MODEL,
            "stream": True,
            "keep_alive": "24h",
            "options": {
                "temperature": 0.1,
                "num_ctx": 2560,
                "num_predict": 480,
            },
            "messages": messages,
        }

        async with LLM_SEMAPHORE:
            try:
                async with httpx.AsyncClient(timeout=120.0) as client:
                    async with client.stream("POST", f"{OLLAMA_URL}/api/chat", json=payload) as resp:
                        resp.raise_for_status()
                        async for line in resp.aiter_lines():
                            if not line:
                                continue
                            chunk = json.loads(line)
                            token = (chunk.get("message") or {}).get("content", "")
                            if token:
                                yield json.dumps({"type": "delta", "content": token}) + "\n"
                            if chunk.get("done"):
                                break
                yield json.dumps({
                    "type": "done",
                    "model": f"ollama:{OLLAMA_MODEL}",
                    "latency_ms": round((time.perf_counter() - t0) * 1000),
                }) + "\n"
            except Exception as exc:
                yield json.dumps({"type": "error", "detail": str(exc)}) + "\n"

    return StreamingResponse(
        event_stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
