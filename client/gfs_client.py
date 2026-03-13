"""
gfs_client.py — GFS Client + CLI
Dùng như thư viện: from client.gfs_client import GFSClient
Dùng CLI:
    python client/gfs_client.py upload <file>
    python client/gfs_client.py download <filename> [dest_dir]
    python client/gfs_client.py list
    python client/gfs_client.py delete <filename>
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import math, argparse
from pathlib import Path

import httpx
import config

MASTER_URL = f"http://{config.MASTER_HOST}:{config.MASTER_PORT}"

# ═══════════════════════════════════════════════════════════════════
class GFSClient:
# ═══════════════════════════════════════════════════════════════════

    # ─── Upload ───────────────────────────────────────────────────
    def upload(self, filepath: str) -> dict:
        """Phân mảnh file và ghi tất cả chunk lên GFS."""
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {filepath}")

        filename = path.name
        data     = path.read_bytes()
        n_chunks = math.ceil(len(data) / config.CHUNK_SIZE) or 1

        print(f"[CLIENT] Uploading '{filename}' ({len(data)} bytes, {n_chunks} chunks)...")

        # 1) Hỏi Master về write plan
        with httpx.Client() as client:
            resp = client.post(f"{MASTER_URL}/write", json={
                "filename":   filename,
                "num_chunks": n_chunks,
            }, timeout=10)
            resp.raise_for_status()
            plan = resp.json()["chunk_plan"]

        # 2) Ghi từng chunk lên ChunkServer(s)
        chunk_to_servers: dict = {}
        with httpx.Client() as client:
            for i, entry in enumerate(plan):
                chunk_id = entry["chunk_id"]
                chunk_data = data[i * config.CHUNK_SIZE : (i + 1) * config.CHUNK_SIZE]
                servers_used = []
                for srv in entry["servers"]:
                    url = f"http://{srv['host']}:{srv['port']}/chunk/{chunk_id}"
                    try:
                        r = client.put(url, content=chunk_data, timeout=30)
                        r.raise_for_status()
                        servers_used.append(srv["cs_id"])
                        print(f"[CLIENT]   Chunk {i+1}/{n_chunks} → [{srv['cs_id']}] ✓")
                    except Exception as e:
                        print(f"[CLIENT]   Chunk {i+1}/{n_chunks} → [{srv['cs_id']}] FAILED: {e}")
                chunk_to_servers[chunk_id] = servers_used

        # 3) Xác nhận với Master
        chunk_ids = [entry["chunk_id"] for entry in plan]
        with httpx.Client() as client:
            resp = client.post(f"{MASTER_URL}/write/confirm", json={
                "filename":        filename,
                "chunk_ids":       chunk_ids,
                "chunk_to_servers": chunk_to_servers,
            }, timeout=10)
            resp.raise_for_status()

        print(f"[CLIENT] Upload complete: '{filename}'")
        return {"filename": filename, "chunks": n_chunks}

    # ─── Download ─────────────────────────────────────────────────
    def download(self, filename: str, dest_dir: str = ".") -> str:
        """Tải file từ GFS và lưu vào dest_dir."""
        print(f"[CLIENT] Downloading '{filename}'...")

        # 1) Hỏi Master về chunk locations
        with httpx.Client() as client:
            resp = client.get(f"{MASTER_URL}/read/{filename}", timeout=10)
            resp.raise_for_status()
            chunks_info = resp.json()["chunks"]

        # 2) Đọc từng chunk từ ChunkServer
        data = b""
        with httpx.Client() as client:
            for i, entry in enumerate(chunks_info):
                chunk_id = entry["chunk_id"]
                downloaded = False
                for srv in entry["servers"]:   # thử từng bản sao
                    url = f"http://{srv['host']}:{srv['port']}/chunk/{chunk_id}"
                    try:
                        r = client.get(url, timeout=30)
                        r.raise_for_status()
                        data += r.content
                        print(f"[CLIENT]   Chunk {i+1}/{len(chunks_info)} ← [{srv['cs_id']}] ✓")
                        downloaded = True
                        break
                    except Exception as e:
                        print(f"[CLIENT]   Chunk {i+1}/{len(chunks_info)} ← [{srv['cs_id']}] FAILED: {e}")
                if not downloaded:
                    raise RuntimeError(f"Cannot retrieve chunk {chunk_id}")

        # 3) Ghi file
        dest = Path(dest_dir) / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        print(f"[CLIENT] Download complete → {dest}")
        return str(dest)

    # ─── List ─────────────────────────────────────────────────────
    def list_files(self) -> list:
        with httpx.Client() as client:
            resp = client.get(f"{MASTER_URL}/files", timeout=10)
            resp.raise_for_status()
            files = resp.json()["files"]
        return files

    # ─── Delete ───────────────────────────────────────────────────
    def delete(self, filename: str):
        with httpx.Client() as client:
            resp = client.delete(f"{MASTER_URL}/file/{filename}", timeout=10)
            resp.raise_for_status()
        print(f"[CLIENT] Deleted '{filename}'")
        return resp.json()


# ═══════════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="GFS Client CLI")
    sub = parser.add_subparsers(dest="command")

    p_upload = sub.add_parser("upload",   help="Upload a file to GFS")
    p_upload.add_argument("filepath", help="Local file to upload")

    p_download = sub.add_parser("download", help="Download a file from GFS")
    p_download.add_argument("filename", help="Filename in GFS")
    p_download.add_argument("dest_dir", nargs="?", default=".", help="Destination directory")

    sub.add_parser("list",   help="List all files in GFS")

    p_delete = sub.add_parser("delete", help="Delete a file from GFS")
    p_delete.add_argument("filename", help="Filename in GFS")

    args = parser.parse_args()
    gfs  = GFSClient()

    if args.command == "upload":
        gfs.upload(args.filepath)
    elif args.command == "download":
        gfs.download(args.filename, args.dest_dir)
    elif args.command == "list":
        files = gfs.list_files()
        if not files:
            print("[CLIENT] No files in GFS.")
        for f in files:
            print(f"  {f['filename']}  ({f['num_chunks']} chunks)")
    elif args.command == "delete":
        gfs.delete(args.filename)
    else:
        parser.print_help()
