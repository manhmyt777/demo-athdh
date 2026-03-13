"""
run_all.py — Khởi động toàn bộ GFS Simulation chỉ với 1 lệnh
Chạy: python run_all.py
"""
import subprocess, sys, time, os, webbrowser, argparse, urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
PY   = sys.executable   # đường dẫn python hiện tại

processes = []

def start(name, cmd, extra_env=None):
    print(f"[LAUNCHER] Starting {name}...")
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    p = subprocess.Popen(
        cmd,
        cwd=BASE,
        env=env,
        creationflags=subprocess.CREATE_NEW_CONSOLE,   # mở terminal mới trên Windows
    )
    processes.append((name, p))
    return p

def open_browser(url: str, force: bool = False):
    """Mở Dashboard trong browser.
    - Mặc định (force=False): dùng new=0 để reuse cửa sổ browser hiện có,
      không mở tab mới nếu browser đã đang mở.
    - force=True: luôn mở tab mới.
    """
    if force:
        webbrowser.open_new_tab(url)
    else:
        webbrowser.open(url, new=0, autoraise=True)

def main():
    parser = argparse.ArgumentParser(description="GFS Simulation Launcher")
    parser.add_argument("--no-browser",    action="store_true", help="Không tự mở browser")
    parser.add_argument("--force-browser", action="store_true", help="Buộc mở tab mới")
    args = parser.parse_args()
    print("=" * 55)
    print("  GFS Simulation Launcher — An toàn Hệ điều hành")
    print("  10 ChunkServers | Google Drive Storage")
    print("=" * 55)

    # 1) Master Server
    start("Master Server", [
        PY, "-m", "uvicorn", "master.master_server:app",
        "--host", "localhost", "--port", "8000", "--reload"
    ])
    print("[LAUNCHER] Waiting for Master to be ready...")
    time.sleep(3)

    # 2) 10 ChunkServers — truyền CS_ID và CS_PORT qua env vars
    chunkservers = [
        ("cs1",  8001), ("cs2",  8002), ("cs3",  8003), ("cs4",  8004),
        ("cs5",  8005), ("cs6",  8006), ("cs7",  8007), ("cs8",  8008),
        ("cs9",  8009), ("cs10", 8010),
    ]

    for cs_id, port in chunkservers:
        start(
            f"ChunkServer [{cs_id}]",
            [PY, "-m", "uvicorn", "chunkserver.chunk_server:app",
             "--host", "localhost", f"--port={port}"],
            extra_env={"CS_ID": cs_id, "CS_PORT": str(port)},
        )
        time.sleep(0.5)   # khởi động dày đặc hơn

    print("[LAUNCHER] Waiting for all ChunkServers to register...")
    time.sleep(3)

    # 3) Mở Dashboard trong trình duyệt
    dashboard_url = "http://localhost:8000/dashboard"
    if args.no_browser:
        print(f"\n[LAUNCHER] Dashboard sẵn sàng (--no-browser): {dashboard_url}")
    else:
        print(f"\n[LAUNCHER] Opening Dashboard: {dashboard_url}")
        open_browser(dashboard_url, force=args.force_browser)

    print("\n[LAUNCHER] ✅ All 10 ChunkServers started!")
    print("  Master Server  : http://localhost:8000")
    for cs_id, port in chunkservers:
        print(f"  ChunkServer {cs_id:<4}: http://localhost:{port}")
    print("  Dashboard      : http://localhost:8000/dashboard")
    print("\nNhấn Ctrl+C để dừng tất cả...")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n[LAUNCHER] Shutting down...")
        for name, p in processes:
            p.terminate()
            print(f"  Stopped {name}")

if __name__ == "__main__":
    main()
