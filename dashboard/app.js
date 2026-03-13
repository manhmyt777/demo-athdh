/* app.js — GFS Dashboard Logic */

const MASTER = "http://localhost:8000";
const WS_URL = "ws://localhost:8000/ws/logs";
const PARALLEL_CHUNKS = 16;      // Số chunk upload song song cùng lúc

let chunkChart = null;
let ws = null;
let uploadController = null;     // AbortController hiện tại
let uploadCancelled = false;

// ─── Init ──────────────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", () => {
    initChart();
    connectWS();
    refreshAll();
    setInterval(refreshAll, 6000);   // auto-refresh mỗi 6 giây
    setupDragDrop();
    document.getElementById("fileInput").addEventListener("change", onFileSelect);
});

// ─── Refresh ───────────────────────────────────────────────────
async function refreshAll() {
    await Promise.all([refreshCluster(), refreshFiles()]);
}

async function refreshCluster() {
    try {
        const res = await fetch(`${MASTER}/cluster`);
        const data = await res.json();
        renderCluster(data);
        updateStats(data);
        updateChart(data.chunkservers);
    } catch {
        document.getElementById("masterStatus").querySelector(".pulse-dot").className = "pulse-dot offline";
    }
}

async function refreshFiles() {
    try {
        const res = await fetch(`${MASTER}/files`);
        const data = await res.json();
        renderFileTable(data.files);
    } catch { /* master offline */ }
}

// ─── Cluster Diagram ──────────────────────────────────────────
function renderCluster(data) {
    const diag = document.getElementById("clusterDiagram");
    diag.innerHTML = `
    <div class="cluster-master">
      <span class="node-icon">🏛️</span>
      <div style="flex:1">
        <div class="node-name">Master Server</div>
        <div class="node-port">:${data.master.port}</div>
      </div>
      <span class="cs-badge online">Online</span>
      <div class="cs-admin-btns">
        <button class="btn-cs-action btn-start-all" onclick="startAll()" title="Start tất cả">▶ All</button>
        <button class="btn-cs-action btn-stop-all"  onclick="stopAll()"  title="Stop tất cả">⏹ All</button>
      </div>
    </div>
    <div class="cluster-arrow">│<br>├──┬──┐</div>
    <div class="cluster-servers" id="csNodes"></div>
  `;

    const wrap = document.getElementById("csNodes");
    data.chunkservers.forEach(cs => {
        const el = document.createElement("div");
        el.className = `cs-node ${cs.status}`;
        el.id = `csNode-${cs.cs_id}`;
        const isOnline = cs.status === "online";
        el.innerHTML = `
      <span class="cs-icon">${isOnline ? "💾" : "💤"}</span>
      <div class="cs-info">
        <div class="cs-id">${cs.cs_id}</div>
        <div class="cs-meta">:${cs.port}</div>
        <div class="cs-chunks">${cs.chunk_count} chunks</div>
      </div>
      <span class="cs-badge ${cs.status}">${cs.status}</span>
      <div class="cs-admin-btns">
        ${isOnline
                ? `<button class="btn-cs-action btn-stop-cs"  onclick="stopCS('${cs.cs_id}')"  title="Dừng server">⏹</button>`
                : `<button class="btn-cs-action btn-start-cs" onclick="startCS('${cs.cs_id}')" title="Khởi động server">▶</button>`
            }
      </div>
    `;
        wrap.appendChild(el);
    });
}

function updateStats(data) {
    document.getElementById("statFiles").textContent = data.total_files;
    document.getElementById("statChunks").textContent = data.total_chunks;
    const online = data.chunkservers.filter(c => c.status === "online").length;
    document.getElementById("statOnline").textContent = `${online}/${data.chunkservers.length}`;
}

// ─── Admin: Start / Stop ChunkServer ─────────────────────────────
async function startCS(csId) {
    const btn = document.querySelector(`#csNode-${csId} .btn-start-cs`);
    if (btn) { btn.disabled = true; btn.textContent = "⏳"; }
    try {
        const res = await fetch(`${MASTER}/admin/start/${csId}`, { method: "POST" });
        if (res.ok) {
            addLog(`🚀 [{csId}] Đang khởi động...`, "ok");
            setTimeout(refreshCluster, 3000);   // chờ 3s rồi refresh
        } else {
            const e = await res.json();
            addLog(`❌ Start [{csId}] thất bại: ${e.detail}`, "error");
        }
    } catch (e) {
        addLog(`❌ Start error: ${e.message}`, "error");
    }
}

async function stopCS(csId) {
    if (!confirm(`Dừng ChunkServer [${csId}]?`)) return;
    const btn = document.querySelector(`#csNode-${csId} .btn-stop-cs`);
    if (btn) { btn.disabled = true; btn.textContent = "⏳"; }
    try {
        const res = await fetch(`${MASTER}/admin/stop/${csId}`, { method: "POST" });
        if (res.ok) {
            addLog(`⛔ [${csId}] Đã dừng`, "warn");
            setTimeout(refreshCluster, 1000);
        } else {
            const e = await res.json();
            addLog(`❌ Stop [${csId}] thất bại: ${e.detail}`, "error");
        }
    } catch (e) {
        addLog(`❌ Stop error: ${e.message}`, "error");
    }
}

async function startAll() {
    addLog("🚀 Đang khởi động tất cả ChunkServer...", "info");
    const res = await fetch(`${MASTER}/cluster`);
    const data = await res.json();
    const offline = data.chunkservers.filter(c => c.status !== "online");
    for (const cs of offline) {
        await fetch(`${MASTER}/admin/start/${cs.cs_id}`, { method: "POST" });
        await new Promise(r => setTimeout(r, 600));
    }
    setTimeout(refreshCluster, 3000);
}

async function stopAll() {
    if (!confirm("Dừng tất cả ChunkServer?")) return;
    addLog("⛔ Đang dừng tất cả ChunkServer...", "warn");
    const res = await fetch(`${MASTER}/cluster`);
    const data = await res.json();
    const online = data.chunkservers.filter(c => c.status === "online");
    for (const cs of online) {
        await fetch(`${MASTER}/admin/stop/${cs.cs_id}`, { method: "POST" });
    }
    setTimeout(refreshCluster, 1500);
}

// ─── Chart ─────────────────────────────────────────────────────
function initChart() {
    const ctx = document.getElementById("chunkChart").getContext("2d");
    chunkChart = new Chart(ctx, {
        type: "bar",
        data: {
            labels: [],
            datasets: [{
                label: "Chunks",
                data: [],
                backgroundColor: ["rgba(99,102,241,0.7)", "rgba(129,140,248,0.7)", "rgba(167,139,250,0.7)"],
                borderColor: ["#6366f1", "#818cf8", "#a78bfa"],
                borderWidth: 1, borderRadius: 6,
            }]
        },
        options: {
            responsive: true, maintainAspectRatio: false,
            plugins: { legend: { display: false } },
            scales: {
                x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(99,115,205,0.1)" } },
                y: { ticks: { color: "#94a3b8", stepSize: 1 }, grid: { color: "rgba(99,115,205,0.1)" }, beginAtZero: true },
            }
        }
    });
}

function updateChart(servers) {
    chunkChart.data.labels = servers.map(s => s.cs_id);
    chunkChart.data.datasets[0].data = servers.map(s => s.chunk_count);
    chunkChart.update();
}

// ─── File Table ────────────────────────────────────────────────
function renderFileTable(files) {
    const tbody = document.getElementById("fileTableBody");
    document.getElementById("fileCount").textContent = files.length;

    if (!files.length) {
        tbody.innerHTML = `<tr class="empty-row"><td colspan="3">Chưa có file nào trong GFS</td></tr>`;
        return;
    }

    tbody.innerHTML = files.map(f => `
    <tr>
      <td>
        <div class="file-name">
          <span class="file-icon">${getFileIcon(f.filename)}</span>
          ${escHtml(f.filename)}
        </div>
      </td>
      <td><span class="chunk-pill">${f.num_chunks}</span></td>
      <td>
        <button class="btn-action btn-dl"  onclick="downloadFile('${escAttr(f.filename)}')">⬇ Tải</button>
        <button class="btn-action btn-del" onclick="deleteFile('${escAttr(f.filename)}')">🗑 Xóa</button>
      </td>
    </tr>
  `).join("");
}

function getFileIcon(name) {
    const ext = name.split(".").pop().toLowerCase();
    const icons = {
        pdf: "📄", txt: "📝", jpg: "🖼️", jpeg: "🖼️", png: "🖼️", mp4: "🎬", mp3: "🎵",
        zip: "📦", rar: "📦", doc: "📝", docx: "📝", xlsx: "📊", py: "🐍", js: "⚙️"
    };
    return icons[ext] || "📁";
}

// ─── Upload ────────────────────────────────────────────────────
function setupDragDrop() {
    const zone = document.getElementById("dropZone");
    zone.addEventListener("dragover", e => { e.preventDefault(); zone.classList.add("drag-over"); });
    zone.addEventListener("dragleave", () => zone.classList.remove("drag-over"));
    zone.addEventListener("drop", e => {
        e.preventDefault(); zone.classList.remove("drag-over");
        handleFiles([...e.dataTransfer.files]);
    });
    zone.addEventListener("click", e => {
        if (e.target.tagName !== "LABEL") document.getElementById("fileInput").click();
    });
}

function onFileSelect(e) { handleFiles([...e.target.files]); e.target.value = ""; }

async function handleFiles(files) {
    for (const file of files) {
        await uploadFile(file);
    }
    await refreshAll();
}

function cancelUpload() {
    if (uploadController) {
        uploadCancelled = true;
        uploadController.abort();
        document.getElementById("progressBar").classList.add("cancelled");
        document.getElementById("uploadLabel").textContent = "⛔ Upload đã bị huỷ";
        document.getElementById("cancelBtn").disabled = true;
        addLog("⛔ Upload cancelled by user", "warn");
        setTimeout(() => {
            document.getElementById("uploadProgress").classList.add("hidden");
            document.getElementById("progressBar").classList.remove("cancelled");
            document.getElementById("cancelBtn").disabled = false;
        }, 2500);
    }
}

async function uploadFile(file) {
    const prog = document.getElementById("uploadProgress");
    const bar = document.getElementById("progressBar");
    const label = document.getElementById("uploadLabel");
    const stats = document.getElementById("progressStats");

    // Reset state
    uploadCancelled = false;
    uploadController = new AbortController();
    const signal = uploadController.signal;

    prog.classList.remove("hidden");
    bar.classList.remove("cancelled");
    bar.style.width = "0%";
    stats.textContent = "";
    document.getElementById("cancelBtn").disabled = false;

    const uploadStart = Date.now();

    try {
        const buffer = await file.arrayBuffer();
        const data = new Uint8Array(buffer);
        const chunkSize = 512 * 1024;   // 512 KB — khớp với config.py (tăng từ 64KB)
        const nChunks = Math.max(1, Math.ceil(data.length / chunkSize));

        // 1) Hỏi Master về write plan
        label.textContent = `[1/3] Xin phép Master Server...`;
        bar.style.width = "5%";
        const planRes = await fetch(`${MASTER}/write`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ filename: file.name, num_chunks: nChunks }),
            signal,
        });
        if (!planRes.ok) {
            const err = await planRes.json();
            addLog(`❌ Upload failed: ${err.detail}`, "error");
            return;
        }
        const plan = (await planRes.json()).chunk_plan;
        if (uploadCancelled) return;

        // 2) Upload chunks song song theo batch (PARALLEL_CHUNKS cùng lúc)
        label.textContent = `[2/3] Đang upload ${nChunks} chunk(s) (${PARALLEL_CHUNKS} luồng song song)...`;
        const chunkToServers = {};
        let doneCount = 0;

        // Hàm upload 1 chunk — tất cả replica cùng lúc
        async function uploadChunk(entry, index) {
            if (uploadCancelled) return;
            const chunkData = data.slice(index * chunkSize, (index + 1) * chunkSize);
            const usedSrvs = [];

            // Upload tới tất cả replica song song
            await Promise.allSettled(
                entry.servers.map(async srv => {
                    if (uploadCancelled) return;
                    try {
                        const r = await fetch(
                            `http://${srv.host}:${srv.port}/chunk/${entry.chunk_id}`,
                            { method: "PUT", body: chunkData, signal }
                        );
                        if (r.ok) usedSrvs.push(srv.cs_id);
                    } catch { /* server offline hoặc abort */ }
                })
            );

            chunkToServers[entry.chunk_id] = usedSrvs;
            doneCount++;

            // Cập nhật tiến trình
            const pct = Math.round(5 + 88 * (doneCount / nChunks));
            const elapsed = (Date.now() - uploadStart) / 1000;
            const speed = ((doneCount * chunkSize) / 1024 / Math.max(elapsed, 0.1)).toFixed(0);
            bar.style.width = `${pct}%`;
            stats.textContent = `Chunk ${doneCount}/${nChunks}  •  ~${speed} KB/s  •  ${elapsed.toFixed(1)}s`;
        }

        // Chạy theo batch với concurrency = PARALLEL_CHUNKS
        for (let i = 0; i < plan.length; i += PARALLEL_CHUNKS) {
            if (uploadCancelled) return;
            const batch = plan.slice(i, i + PARALLEL_CHUNKS);
            await Promise.all(batch.map((entry, j) => uploadChunk(entry, i + j)));
        }
        if (uploadCancelled) return;

        // 3) Xác nhận Master
        label.textContent = `[3/3] Xác nhận với Master...`;
        const confirmRes = await fetch(`${MASTER}/write/confirm`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                filename: file.name,
                chunk_ids: plan.map(e => e.chunk_id),
                chunk_to_servers: chunkToServers,
            }),
            signal,
        });

        if (confirmRes.ok) {
            bar.style.width = "100%";
            const total = ((Date.now() - uploadStart) / 1000).toFixed(1);
            label.textContent = `✅ Upload thành công: ${file.name} (${total}s)`;
            stats.textContent = `${nChunks} chunks  •  ${PARALLEL_CHUNKS} luồng  •  tổng ${total}s`;
            addLog(`✅ Upload: '${file.name}' (${nChunks} chunks, ${total}s)`, "ok");
        }
    } catch (e) {
        if (e.name === "AbortError" || uploadCancelled) return;  // user huỷ — không báo lỗi
        label.textContent = `❌ Lỗi: ${e.message}`;
        addLog(`❌ Upload error: ${e.message}`, "error");
    } finally {
        uploadController = null;
        if (!uploadCancelled) setTimeout(() => prog.classList.add("hidden"), 3500);
    }
}

// ─── Download ──────────────────────────────────────────────────
async function downloadFile(filename) {
    const modal = document.getElementById("downloadModal");
    const bar = document.getElementById("dlProgressBar");
    const info = document.getElementById("dlInfo");
    modal.classList.remove("hidden");
    bar.style.width = "0%";
    info.textContent = "Hỏi Master Server...";

    try {
        const res = await fetch(`${MASTER}/read/${encodeURIComponent(filename)}`);
        if (!res.ok) throw new Error((await res.json()).detail);
        const chunks = (await res.json()).chunks;
        bar.style.width = "10%";

        const parts = [];
        for (let i = 0; i < chunks.length; i++) {
            const entry = chunks[i];
            info.textContent = `Tải chunk ${i + 1}/${chunks.length}...`;
            let got = false;
            for (const srv of entry.servers) {
                try {
                    const r = await fetch(`http://${srv.host}:${srv.port}/chunk/${entry.chunk_id}`);
                    if (r.ok) { parts.push(await r.arrayBuffer()); got = true; break; }
                } catch { /* try next */ }
            }
            if (!got) throw new Error(`Không lấy được chunk ${i + 1}`);
            bar.style.width = `${10 + 88 * ((i + 1) / chunks.length)}%`;
        }

        // Ghép và tải về
        const blob = new Blob(parts);
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = filename; a.click();
        URL.revokeObjectURL(url);
        bar.style.width = "100%";
        info.textContent = `✅ Hoàn thành: ${filename}`;
        addLog(`📥 Download: '${filename}'`, "ok");
        setTimeout(() => modal.classList.add("hidden"), 1500);
    } catch (e) {
        info.textContent = `❌ ${e.message}`;
        addLog(`❌ Download error: ${e.message}`, "error");
        setTimeout(() => modal.classList.add("hidden"), 2500);
    }
}

// ─── Delete ────────────────────────────────────────────────────
async function deleteFile(filename) {
    if (!confirm(`Xóa file "${filename}"?`)) return;
    try {
        const res = await fetch(`${MASTER}/file/${encodeURIComponent(filename)}`, { method: "DELETE" });
        if (!res.ok) throw new Error((await res.json()).detail);
        addLog(`🗑️ Deleted: '${filename}'`, "warn");
        await refreshFiles();
    } catch (e) {
        addLog(`❌ Delete error: ${e.message}`, "error");
    }
}

// ─── WebSocket Log ─────────────────────────────────────────────
function connectWS() {
    const badge = document.getElementById("wsBadge");
    badge.textContent = "connecting...";
    badge.className = "ws-badge connecting";

    ws = new WebSocket(WS_URL);

    ws.onopen = () => {
        badge.textContent = "connected";
        badge.className = "ws-badge connected";
    };

    ws.onmessage = (e) => {
        const line = e.data;
        let cls = "log-line";
        if (line.includes("⚠️") || line.includes("OFFLINE")) cls += " warn";
        else if (line.includes("❌") || line.includes("ERROR")) cls += " error";
        else if (line.includes("✅") || line.includes("ONLINE")) cls += " ok";
        else if (line.includes("📝") || line.includes("📖") || line.includes("🚀")) cls += " info";
        addLog(line, "", cls);
    };

    ws.onclose = () => {
        badge.textContent = "disconnected";
        badge.className = "ws-badge disconnected";
        setTimeout(connectWS, 4000);   // tự kết nối lại
    };

    ws.onerror = () => ws.close();
}

function addLog(msg, type = "", cls = "") {
    const panel = document.getElementById("logPanel");
    const div = document.createElement("div");
    div.className = cls || `log-line ${type}`;
    div.textContent = msg;
    panel.appendChild(div);
    panel.scrollTop = panel.scrollHeight;

    // Giữ tối đa 200 dòng
    while (panel.children.length > 200) panel.removeChild(panel.firstChild);
}

function clearLog() { document.getElementById("logPanel").innerHTML = ""; }

// ─── Helpers ───────────────────────────────────────────────────
function escHtml(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
function escAttr(s) { return s.replace(/"/g, "&quot;"); }
