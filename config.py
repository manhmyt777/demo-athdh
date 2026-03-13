# config.py — GFS Simulation Configuration

# ─── Chunk Settings ───────────────────────────────────────────────
CHUNK_SIZE = 512 * 1024         # 512 KB per chunk (tăng từ 64KB để giảm HTTP roundtrip)
REPLICATION_FACTOR = 3          # Số lượng bản sao mỗi chunk

# ─── Master Server ────────────────────────────────────────────────
MASTER_HOST = "localhost"
MASTER_PORT = 8000

# ─── ChunkServer Registry (10 nodes) ─────────────────────────────
# Điều chỉnh đường dẫn storage nếu ổ Google Drive không phải G:\
CHUNKSERVERS = {
    "cs1":  {"host": "localhost", "port": 8001, "storage": "G:/My Drive/gfs_chunks/server_1"},
    "cs2":  {"host": "localhost", "port": 8002, "storage": "G:/My Drive/gfs_chunks/server_2"},
    "cs3":  {"host": "localhost", "port": 8003, "storage": "G:/My Drive/gfs_chunks/server_3"},
    "cs4":  {"host": "localhost", "port": 8004, "storage": "G:/My Drive/gfs_chunks/server_4"},
    "cs5":  {"host": "localhost", "port": 8005, "storage": "G:/My Drive/gfs_chunks/server_5"},
    "cs6":  {"host": "localhost", "port": 8006, "storage": "G:/My Drive/gfs_chunks/server_6"},
    "cs7":  {"host": "localhost", "port": 8007, "storage": "G:/My Drive/gfs_chunks/server_7"},
    "cs8":  {"host": "localhost", "port": 8008, "storage": "G:/My Drive/gfs_chunks/server_8"},
    "cs9":  {"host": "localhost", "port": 8009, "storage": "G:/My Drive/gfs_chunks/server_9"},
    "cs10": {"host": "localhost", "port": 8010, "storage": "G:/My Drive/gfs_chunks/server_10"},
}

# ─── Heartbeat Settings ───────────────────────────────────────────
HEARTBEAT_INTERVAL = 5          # ChunkServer gửi heartbeat mỗi N giây
HEARTBEAT_TIMEOUT  = 15         # Master đánh dấu offline sau N giây không nhận
