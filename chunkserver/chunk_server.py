"""
chunk_server.py — GFS ChunkServer
Chạy bằng run_all.py hoặc thủ công:
    set CS_ID=cs1 && set CS_PORT=8001 && uvicorn chunkserver.chunk_server:app --port 8001
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import asyncio, time
from pathlib import Path

import aiofiles
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

import config

# ─── Đọc cấu hình từ Environment Variables ────────────────────────
CS_ID   = os.environ.get("CS_ID",   "cs1")
CS_PORT = int(os.environ.get("CS_PORT", "8001"))

# Lấy storage path từ config
if CS_ID not in config.CHUNKSERVERS:
    print(f"[ERROR] Unknown ChunkServer ID '{CS_ID}'. Check config.py")
    sys.exit(1)

CS_HOST    = config.CHUNKSERVERS[CS_ID]["host"]
STORAGE    = Path(config.CHUNKSERVERS[CS_ID]["storage"])
MASTER_URL = f"http://{config.MASTER_HOST}:{config.MASTER_PORT}"

# ─── App ──────────────────────────────────────────────────────────
app = FastAPI(title=f"GFS ChunkServer [{CS_ID}]")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

# ─── Startup ──────────────────────────────────────────────────────
@app.on_event("startup")
async def startup():
    # Tạo thư mục lưu chunk trên Google Drive (nếu chưa có)
    STORAGE.mkdir(parents=True, exist_ok=True)
    print(f"[{CS_ID}] Storage: {STORAGE}")

    # Đăng ký với Master
    existing_chunks = [f.stem for f in STORAGE.glob("*.chunk")]
    async with httpx.AsyncClient() as client:
        try:
            await client.post(f"{MASTER_URL}/register", json={
                "cs_id": CS_ID,
                "host":  CS_HOST,
                "port":  CS_PORT,
                "chunk_count": len(existing_chunks),
            }, timeout=5)
            print(f"[{CS_ID}] Registered with Master at {MASTER_URL}")
        except Exception as e:
            print(f"[{CS_ID}] WARNING: Could not register with Master: {e}")

    # Khởi động heartbeat
    asyncio.create_task(send_heartbeat())

# ─── Heartbeat ────────────────────────────────────────────────────
async def send_heartbeat():
    async with httpx.AsyncClient() as client:
        while True:
            await asyncio.sleep(config.HEARTBEAT_INTERVAL)
            chunks = [f.stem for f in STORAGE.glob("*.chunk")]
            try:
                await client.post(f"{MASTER_URL}/heartbeat", json={
                    "cs_id":       CS_ID,
                    "chunk_count": len(chunks),
                    "chunks":      chunks,
                }, timeout=5)
            except Exception:
                pass   # Master tạm thời không có mặt, thử lại sau

# ─── Chunk Endpoints ──────────────────────────────────────────────
@app.put("/chunk/{chunk_id}")
async def store_chunk(chunk_id: str, request: Request):
    """Nhận và lưu chunk vào Google Drive storage."""
    data = await request.body()
    if not data:
        raise HTTPException(400, "Empty chunk data")
    chunk_path = STORAGE / f"{chunk_id}.chunk"
    async with aiofiles.open(chunk_path, "wb") as f:
        await f.write(data)
    print(f"[{CS_ID}] Stored chunk {chunk_id} ({len(data)} bytes)")
    return {"status": "ok", "chunk_id": chunk_id, "size": len(data)}

@app.get("/chunk/{chunk_id}")
async def get_chunk(chunk_id: str):
    """Trả về nội dung chunk."""
    chunk_path = STORAGE / f"{chunk_id}.chunk"
    if not chunk_path.exists():
        raise HTTPException(404, f"Chunk {chunk_id} not found")
    async with aiofiles.open(chunk_path, "rb") as f:
        data = await f.read()
    return Response(content=data, media_type="application/octet-stream")

@app.delete("/chunk/{chunk_id}")
async def delete_chunk(chunk_id: str):
    """Xóa chunk khỏi storage."""
    chunk_path = STORAGE / f"{chunk_id}.chunk"
    if not chunk_path.exists():
        raise HTTPException(404, f"Chunk {chunk_id} not found")
    chunk_path.unlink()
    print(f"[{CS_ID}] Deleted chunk {chunk_id}")
    return {"status": "ok"}

@app.get("/chunks")
async def list_chunks():
    """Danh sách tất cả chunk đang lưu."""
    chunks = []
    for f in STORAGE.glob("*.chunk"):
        chunks.append({
            "chunk_id": f.stem,
            "size": f.stat().st_size,
        })
    return {"cs_id": CS_ID, "storage": str(STORAGE), "chunks": chunks}

@app.get("/health")
async def health():
    return {"cs_id": CS_ID, "status": "online", "port": CS_PORT}
