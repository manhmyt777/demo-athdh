"""
master_server.py — GFS Master Server
Chạy: uvicorn master.master_server:app --host localhost --port 8000
"""
import sys, os, subprocess, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import uuid, time, asyncio
from datetime import datetime
from typing import Dict, List

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import config

# ─── Paths ────────────────────────────────────────────────────────
BASE_DIR   = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_FILE = os.path.join(BASE_DIR, "master_state.json")

# ─── App ──────────────────────────────────────────────────────────
app = FastAPI(title="GFS Master Server")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

# ─── In-memory State ──────────────────────────────────────────────
# files:      { filename: [chunk_id, ...] }
files:       Dict[str, List[str]] = {}
# chunk_map:  { chunk_id: [cs_id, ...] }
chunk_map:   Dict[str, List[str]] = {}
# chunkservers: { cs_id: { host, port, last_heartbeat, status, chunk_count } }
chunkservers: Dict[str, dict] = {}
# cs_processes: { cs_id: Popen } — track processes từ Dashboard
cs_processes: Dict[str, subprocess.Popen] = {}
# WebSocket log clients
log_clients: List[WebSocket] = []

# ─── Persistent State ─────────────────────────────────────────────
def save_state():
    """Lưu files và chunk_map ra JSON để sống qua reload."""
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"files": files, "chunk_map": chunk_map}, f, indent=2)
    except Exception as e:
        print(f"[MASTER] WARNING: Cannot save state: {e}")

def load_state():
    """Đọc state từ JSON khi khởi động (sau reload hoặc restart)."""
    global files, chunk_map
    if not os.path.exists(STATE_FILE):
        print("[MASTER] No saved state found — starting fresh")
        return
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        files.update(data.get("files", {}))
        chunk_map.update(data.get("chunk_map", {}))
        print(f"[MASTER] State restored: {len(files)} files, {len(chunk_map)} chunks")
    except Exception as e:
        print(f"[MASTER] WARNING: Cannot load state: {e}")

# ─── Models ───────────────────────────────────────────────────────
class RegisterRequest(BaseModel):
    cs_id: str
    host: str
    port: int
    chunk_count: int = 0

class HeartbeatRequest(BaseModel):
    cs_id: str
    chunk_count: int = 0
    chunks: List[str] = []

class WriteRequest(BaseModel):
    filename: str
    num_chunks: int

class WriteConfirmRequest(BaseModel):
    filename: str
    chunk_ids: List[str]
    chunk_to_servers: Dict[str, List[str]]

# ─── Helpers ──────────────────────────────────────────────────────
def now_str() -> str:
    return datetime.now().strftime("%H:%M:%S")

async def broadcast_log(msg: str):
    stamped = f"[{now_str()}] {msg}"
    print(stamped)
    dead = []
    for ws in log_clients:
        try:
            await ws.send_text(stamped)
        except Exception:
            dead.append(ws)
    for ws in dead:
        log_clients.remove(ws)

def online_servers() -> List[str]:
    return [sid for sid, info in chunkservers.items() if info["status"] == "online"]

def pick_servers(n: int) -> List[str]:
    avail = online_servers()
    return avail[:n] if len(avail) >= n else avail

# ─── Background: Heartbeat Monitor ────────────────────────────────
async def heartbeat_monitor():
    while True:
        await asyncio.sleep(config.HEARTBEAT_INTERVAL)
        now = time.time()
        for cs_id, info in chunkservers.items():
            prev = info["status"]
            if now - info["last_heartbeat"] > config.HEARTBEAT_TIMEOUT:
                info["status"] = "offline"
                if prev == "online":
                    await broadcast_log(f"⚠️  ChunkServer [{cs_id}] went OFFLINE")
            else:
                if prev == "offline":
                    await broadcast_log(f"✅  ChunkServer [{cs_id}] is back ONLINE")
                info["status"] = "online"

@app.on_event("startup")
async def startup():
    load_state()   # ← khôi phục state sau reload/restart
    asyncio.create_task(heartbeat_monitor())
    await broadcast_log(f"🚀  Master Server started — {len(files)} files in state")

# ─── ChunkServer Registration ─────────────────────────────────────
@app.post("/register")
async def register(req: RegisterRequest):
    chunkservers[req.cs_id] = {
        "host": req.host,
        "port": req.port,
        "last_heartbeat": time.time(),
        "status": "online",
        "chunk_count": req.chunk_count,
    }
    await broadcast_log(f"📥  ChunkServer [{req.cs_id}] registered at {req.host}:{req.port}")
    return {"status": "ok"}

@app.post("/heartbeat")
async def heartbeat(req: HeartbeatRequest):
    if req.cs_id in chunkservers:
        chunkservers[req.cs_id]["last_heartbeat"] = time.time()
        chunkservers[req.cs_id]["status"] = "online"
        chunkservers[req.cs_id]["chunk_count"] = req.chunk_count
        for chunk_id in req.chunks:
            if chunk_id not in chunk_map:
                chunk_map[chunk_id] = []
            if req.cs_id not in chunk_map[chunk_id]:
                chunk_map[chunk_id].append(req.cs_id)
    return {"status": "ok"}

# ─── Write Flow ───────────────────────────────────────────────────
@app.post("/write")
async def request_write(req: WriteRequest):
    if req.filename in files:
        raise HTTPException(409, f"File '{req.filename}' already exists")
    servers = pick_servers(config.REPLICATION_FACTOR)
    if not servers:
        raise HTTPException(503, "No ChunkServer available")
    chunk_ids = [str(uuid.uuid4()) for _ in range(req.num_chunks)]
    chunk_to_servers: Dict[str, List[str]] = {cid: servers for cid in chunk_ids}
    plan = []
    for cid in chunk_ids:
        cs_info = [{"cs_id": sid, "host": chunkservers[sid]["host"], "port": chunkservers[sid]["port"]}
                   for sid in chunk_to_servers[cid]]
        plan.append({"chunk_id": cid, "servers": cs_info})
    await broadcast_log(f"📝  Write plan for '{req.filename}': {req.num_chunks} chunks × {len(servers)} replicas")
    return {"filename": req.filename, "chunk_plan": plan}

@app.post("/write/confirm")
async def confirm_write(req: WriteConfirmRequest):
    files[req.filename] = req.chunk_ids
    for cid, sids in req.chunk_to_servers.items():
        chunk_map[cid] = sids
    save_state()   # ← persist ngay sau khi ghi
    await broadcast_log(f"✅  File '{req.filename}' committed ({len(req.chunk_ids)} chunks)")
    return {"status": "ok"}

# ─── Read Flow ────────────────────────────────────────────────────
@app.get("/read/{filename}")
async def request_read(filename: str):
    if filename not in files:
        raise HTTPException(404, f"File '{filename}' not found")
    chunk_ids = files[filename]
    result = []
    for cid in chunk_ids:
        servers_for_chunk = chunk_map.get(cid, [])
        cs_info = [{"cs_id": sid, "host": chunkservers[sid]["host"], "port": chunkservers[sid]["port"]}
                   for sid in servers_for_chunk
                   if sid in chunkservers and chunkservers[sid]["status"] == "online"]
        if not cs_info:
            raise HTTPException(503, f"No available server for chunk {cid}")
        result.append({"chunk_id": cid, "servers": cs_info})
    await broadcast_log(f"📖  Read request for '{filename}'")
    return {"filename": filename, "chunks": result}

# ─── Delete ───────────────────────────────────────────────────────
@app.delete("/file/{filename}")
async def delete_file(filename: str):
    if filename not in files:
        raise HTTPException(404, f"File '{filename}' not found")

    chunk_ids = files.pop(filename)
    await broadcast_log(f"🗑️   Bắt đầu xoá '{filename}' ({len(chunk_ids)} chunks)...")

    # Thu thập (chunk_id, cs_id, host, port) từ chunk_map (đã được persist)
    delete_tasks = []
    for cid in chunk_ids:
        server_ids = chunk_map.pop(cid, [])
        if server_ids:
            for sid in server_ids:
                # Ưu tiên dùng thông tin live từ chunkservers, fallback sang config
                if sid in chunkservers:
                    info = chunkservers[sid]
                    delete_tasks.append((cid, sid, info["host"], info["port"]))
                elif sid in config.CHUNKSERVERS:
                    cfg = config.CHUNKSERVERS[sid]
                    delete_tasks.append((cid, sid, cfg["host"], cfg["port"]))
        else:
            # chunk_map không có entry (file upload từ trước khi có persist)
            # → thử tất cả servers như fallback cuối cùng
            await broadcast_log(f"⚠️   chunk_map rỗng cho chunk {cid[:8]}… → thử tất cả servers")
            for sid, cfg in config.CHUNKSERVERS.items():
                delete_tasks.append((cid, sid, cfg["host"], cfg["port"]))

    # Lưu state ngay sau khi pop (dù chưa xoá vật lý, ít nhất metadata đã sạch)
    save_state()

    await broadcast_log(f"🗑️   Gửi {len(delete_tasks)} lệnh xoá replica...")

    async def delete_one(chunk_id: str, cs_id: str, host: str, port: int):
        url = f"http://{host}:{port}/chunk/{chunk_id}"
        try:
            async with httpx.AsyncClient() as client:
                r = await client.delete(url, timeout=8)
            if r.status_code == 200:
                await broadcast_log(f"🗑️   [{cs_id}] {chunk_id[:8]}… ✓")
            elif r.status_code == 404:
                await broadcast_log(f"ℹ️   [{cs_id}] {chunk_id[:8]}… không tồn tại")
            else:
                await broadcast_log(f"⚠️   [{cs_id}] {chunk_id[:8]}… HTTP {r.status_code}")
        except Exception as e:
            await broadcast_log(f"⚠️   [{cs_id}] Không kết nối: {e}")

    if delete_tasks:
        await asyncio.gather(*[delete_one(cid, sid, h, p) for cid, sid, h, p in delete_tasks])

    await broadcast_log(f"✅  '{filename}' đã xoá ({len(chunk_ids)} chunks, {len(delete_tasks)} replicas)")
    return {"status": "ok", "chunks_removed": chunk_ids, "replicas_deleted": len(delete_tasks)}

# ─── Dashboard API ────────────────────────────────────────────────
@app.get("/files")
async def list_files():
    return {"files": [{"filename": fn, "num_chunks": len(cids), "chunk_ids": cids}
                      for fn, cids in files.items()]}

@app.get("/cluster")
async def cluster_status():
    cs_list = []
    for sid, cfg in config.CHUNKSERVERS.items():
        info    = chunkservers.get(sid, {})
        proc    = cs_processes.get(sid)
        managed = proc is not None and proc.poll() is None
        cs_list.append({
            "cs_id":       sid,
            "host":        cfg["host"],
            "port":        cfg["port"],
            "status":      info.get("status", "offline"),
            "chunk_count": info.get("chunk_count", 0),
            "last_heartbeat": info.get("last_heartbeat", 0),
            "managed":     managed,
        })
    return {
        "master":       {"host": config.MASTER_HOST, "port": config.MASTER_PORT, "status": "online"},
        "chunkservers": cs_list,
        "total_files":  len(files),
        "total_chunks": len(chunk_map),
    }

# ─── Admin: Start / Stop ChunkServer ─────────────────────────────
@app.post("/admin/start/{cs_id}")
async def admin_start(cs_id: str):
    if cs_id not in config.CHUNKSERVERS:
        raise HTTPException(404, f"Unknown ChunkServer: {cs_id}")
    existing = cs_processes.get(cs_id)
    if existing and existing.poll() is None:
        raise HTTPException(409, f"ChunkServer [{cs_id}] đang chạy rồi")

    cfg  = config.CHUNKSERVERS[cs_id]
    port = cfg["port"]
    env  = os.environ.copy()
    env["CS_ID"]   = cs_id
    env["CS_PORT"] = str(port)

    p = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "chunkserver.chunk_server:app",
         "--host", "localhost", f"--port={port}"],
        cwd=BASE_DIR,
        env=env,
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )
    cs_processes[cs_id] = p
    await broadcast_log(f"🚀  ChunkServer [{cs_id}] đang khởi động (port {port}, PID {p.pid})...")
    return {"status": "ok", "cs_id": cs_id, "port": port, "pid": p.pid}

@app.post("/admin/stop/{cs_id}")
async def admin_stop(cs_id: str):
    proc = cs_processes.get(cs_id)
    if not proc or proc.poll() is not None:
        if cs_id in chunkservers:
            chunkservers[cs_id]["status"] = "offline"
        raise HTTPException(404, f"Không có process đang chạy cho [{cs_id}]")

    pid = proc.pid
    # Fix Windows: taskkill /F /T để kill toàn bộ process tree
    result = subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(pid)],
        capture_output=True, text=True
    )
    cs_processes.pop(cs_id, None)
    if cs_id in chunkservers:
        chunkservers[cs_id]["status"] = "offline"
    await broadcast_log(f"⛔  ChunkServer [{cs_id}] đã dừng (PID {pid})")
    return {"status": "ok", "cs_id": cs_id}

# ─── WebSocket Log ────────────────────────────────────────────────
@app.websocket("/ws/logs")
async def ws_logs(websocket: WebSocket):
    await websocket.accept()
    log_clients.append(websocket)
    await websocket.send_text(f"[{now_str()}] 🔌  Dashboard connected")
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        if websocket in log_clients:
            log_clients.remove(websocket)

# ─── Serve Dashboard ──────────────────────────────────────────────
dashboard_dir = os.path.join(BASE_DIR, "dashboard")
if os.path.isdir(dashboard_dir):
    app.mount("/dashboard", StaticFiles(directory=dashboard_dir, html=True), name="dashboard")
