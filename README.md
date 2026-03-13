# GFS Simulation — An Toàn Hệ Điều Hành

Mô phỏng Google File System (GFS) sử dụng Google Drive for Desktop làm storage backend.

## Kiến trúc hệ thống

```
Client / Dashboard
        │
        ▼
Master Server (port 8000)      ← Quản lý metadata, namespace
        │
   ┌────┼────┐  ...
   ▼    ▼    ▼
 cs1  cs2  cs10              ← ChunkServer (port 8001–8010)
 (G:\My Drive\gfs_chunks\server_X)
```

## Cài đặt

```bash
# 1. Clone project
git clone https://github.com/manhmyt777/demo-athdh.git
cd demo-athdh/gfs-simulation

# 2. Cài dependencies
pip install -r requirements.txt
```

## Cấu hình Google Drive

Mở `config.py` và điều chỉnh ký tự ổ đĩa Google Drive cho phù hợp:

```python
# Mặc định dùng G:\  — thay bằng ký tự ổ Drive của bạn
"storage": "G:/My Drive/gfs_chunks/server_1"
```

## Chạy hệ thống

```bash
# Khởi động tất cả (Master + 10 ChunkServer + mở Dashboard)
python run_all.py

# Không tự mở browser (nếu Dashboard đã mở sẵn)
python run_all.py --no-browser
```

## Dashboard

Truy cập: http://localhost:8000/dashboard

Tính năng:
- Xem trạng thái cluster (10 ChunkServers)
- Upload / Download / Xoá file
- Start / Stop từng ChunkServer ngay trên Dashboard
- Live log via WebSocket

## CLI Client

```bash
# Upload
python client/gfs_client.py upload <file>

# Download
python client/gfs_client.py download <filename> <output_path>

# Liệt kê file
python client/gfs_client.py list

# Xoá file
python client/gfs_client.py delete <filename>
```

## Công nghệ sử dụng

| Thành phần | Công nghệ |
|---|---|
| Master / ChunkServer | Python, FastAPI, uvicorn |
| Client | Python, httpx |
| Dashboard | HTML, CSS, JavaScript |
| Storage | Google Drive for Desktop |
| Real-time log | WebSocket |
