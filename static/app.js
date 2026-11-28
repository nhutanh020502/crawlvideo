// State
let currentMode = "playlist";
let currentTaskId = null;
let pollInterval = null;
let scannedItems = [];
let libraryClips = [];
let currentFilter = "ALL";
let currentSeriesFilter = "";
let isTikTokLoggedIn = false;

// Switch between Main Tabs
function switchMainTab(tab) {
  const crawlView = document.getElementById("view-crawl");
  const libView = document.getElementById("view-library");
  const tabBtnCrawl = document.getElementById("tab-btn-crawl");
  const tabBtnLib = document.getElementById("tab-btn-library");

  if (tab === "crawl") {
    libView.classList.add("hidden");
    libView.classList.remove("flex");
    crawlView.classList.remove("hidden");
    crawlView.classList.add("grid");

    tabBtnCrawl.className = "pb-3 font-semibold text-indigo-400 border-b-2 border-indigo-500 flex items-center gap-2";
    tabBtnLib.className = "pb-3 font-semibold text-zinc-400 hover:text-zinc-200 border-b-2 border-transparent flex items-center gap-2";
  } else {
    crawlView.classList.add("hidden");
    crawlView.classList.remove("grid");
    libView.classList.remove("hidden");
    libView.classList.add("flex");

    tabBtnLib.className = "pb-3 font-semibold text-indigo-400 border-b-2 border-indigo-500 flex items-center gap-2";
    tabBtnCrawl.className = "pb-3 font-semibold text-zinc-400 hover:text-zinc-200 border-b-2 border-transparent flex items-center gap-2";
    loadSeriesList();
    loadLibrary();
  }
}

// Switch Crawl Mode
function setMode(mode) {
  currentMode = mode || "playlist";
}

// Paste from Clipboard helper
async function pasteFromClipboard() {
  try {
    const text = await navigator.clipboard.readText();
    if (text) {
      const input = document.getElementById("input-query");
      input.value = text.trim();
      input.dispatchEvent(new Event("input"));
      logToConsole("Đã dán từ clipboard: " + text.trim().substring(0, 50) + "...");
    }
  } catch (err) {
    alert("Vui lòng cho phép quyền truy cập Clipboard trong trình duyệt.");
  }
}

// Open download folder on Windows
async function openFolder() {
  try {
    const res = await fetch("/api/open-folder", { method: "POST" });
    const data = await res.json();
    if (data.status === "ok") {
      logToConsole("Đã mở thư mục downloads trong Windows Explorer.");
    }
  } catch (err) {
    console.error(err);
  }
}

// Fetch stats
async function updateStats() {
  try {
    const res = await fetch("/api/stats");
    const data = await res.json();
    document.getElementById("stat-count").textContent = `${data.total_videos} video`;
    document.getElementById("stat-r2").textContent = `${data.uploaded_count || 0}`;
    document.getElementById("lib-count-badge").textContent = data.total_videos;
  } catch (err) {
    console.error(err);
  }
}

// BƯỚC 1: Quét tìm các tập phim để người dùng kiểm tra trước
async function startScan() {
  const platform = document.querySelector('input[name="platform"]:checked').value;
  const query = document.getElementById("input-query").value.trim();
  const max_count = parseInt(document.getElementById("select-count").value);
  const duration_filter = document.getElementById("select-duration").value;
  const skip_existing = document.getElementById("check-skip-existing").checked;

  if (!query) {
    alert("Vui lòng nhập từ khóa hoặc đường dẫn URL!");
    return;
  }

  const btnScan = document.getElementById("btn-scan");
  const origText = document.getElementById("btn-scan-text").textContent;
  btnScan.disabled = true;
  document.getElementById("btn-scan-text").textContent = "ĐANG QUÉT BÓC TÁCH...";
  setTaskBadge("running", "Đang quét bóc tách");

  const container = document.getElementById("items-container");
  container.innerHTML = `
    <div class="py-12 text-center text-zinc-400 text-xs flex flex-col items-center gap-3">
      <div class="w-7 h-7 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin"></div>
      <span>Đang quét bóc tách các tập phim từ ${platform.toUpperCase()}... Vui lòng đợi vài giây!</span>
    </div>`;

  logToConsole(`Bắt đầu quét tìm các tập phim từ: "${query}"...`);

  try {
    const res = await fetch("/api/scan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        platform,
        mode: currentMode,
        query,
        max_count,
        duration_filter,
        skip_existing
      })
    });

    const data = await res.json();
    if (!res.ok) {
      alert("Lỗi quét: " + (data.detail || "Không thể quét tập phim."));
      setTaskBadge("failed", "Lỗi quét");
      return;
    }

    scannedItems = data.items || [];
    logToConsole(`✓ Quét hoàn tất! Tìm thấy ${scannedItems.length} tập phim thuộc bộ '${data.series_title}'.`);
    setTaskBadge("completed", `Đã quét ${scannedItems.length} tập`);

    // Tự động điền tên bộ phim quét được vào ô đặt tên
    const inputSeriesName = document.getElementById("input-series-name");
    if (inputSeriesName && data.series_title) {
      inputSeriesName.value = data.series_title;
    }
    loadSeriesList();

    document.getElementById("step-2-container").classList.remove("hidden");
    renderScannedItems();
    updateSelectedCount();
  } catch (err) {
    alert("Không thể kết nối đến máy chủ: " + err.message);
    setTaskBadge("failed", "Lỗi mạng");
  } finally {
    btnScan.disabled = false;
    document.getElementById("btn-scan-text").textContent = origText;
    lucide.createIcons();
  }
}

// Render danh sách các tập phim kèm Checkbox
function renderScannedItems() {
  const container = document.getElementById("items-container");
  if (!scannedItems || scannedItems.length === 0) {
    container.innerHTML = `
      <div class="py-12 text-center text-zinc-500 text-xs flex flex-col items-center gap-2">
        <i data-lucide="inbox" class="w-8 h-8 text-zinc-600"></i>
        <span>Không tìm thấy tập phim nào phù hợp.</span>
      </div>`;
    lucide.createIcons();
    return;
  }

  let html = "";
  scannedItems.forEach((item, idx) => {
    const epBadge = item.episode !== null && item.episode !== undefined
      ? `<span class="bg-indigo-500/20 text-indigo-300 border border-indigo-500/30 font-bold px-1.5 py-0.5 rounded text-[10px]">Tập ${item.episode}</span>`
      : "";
    const isChecked = item.selected ? "checked" : "";
    const isDownloadedBadge = item.is_downloaded 
      ? `<span class="text-[10px] bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 px-1.5 py-0.5 rounded">Đã tải trước đó</span>`
      : "";

    html += `
      <div class="p-2.5 rounded-xl border border-zinc-800 hover:border-zinc-700 bg-zinc-950/60 flex items-center gap-3 transition">
        <input type="checkbox" id="chk-item-${idx}" ${isChecked} onchange="toggleItemSelect(${idx})" class="w-4 h-4 rounded bg-zinc-900 border-zinc-700 text-indigo-600 focus:ring-0 cursor-pointer">
        
        <div class="relative w-16 h-10 bg-zinc-900 rounded-lg overflow-hidden flex-shrink-0 border border-zinc-800">
          ${item.thumbnail ? `<img src="${item.thumbnail}" class="w-full h-full object-cover">` : `<div class="w-full h-full flex items-center justify-center text-zinc-600"><i data-lucide="video" class="w-4 h-4"></i></div>`}
        </div>

        <div class="flex-1 min-w-0 flex flex-col gap-0.5">
          <div class="flex items-center gap-1.5">
            ${epBadge}
            <span class="text-xs font-semibold text-zinc-200 truncate">${item.title}</span>
          </div>
          <div class="flex items-center gap-2 text-[10px] text-zinc-400">
            <span>${item.channel || "TikTok"}</span>
            <span>•</span>
            <span>${formatDuration(item.duration)}</span>
            ${isDownloadedBadge}
          </div>
        </div>

        <a href="${item.url}" target="_blank" title="Xem link gốc" class="text-zinc-500 hover:text-zinc-200 p-1 rounded">
          <i data-lucide="external-link" class="w-3.5 h-3.5"></i>
        </a>
      </div>
    `;
  });

  container.innerHTML = html;
  lucide.createIcons();
}

function toggleItemSelect(idx) {
  scannedItems[idx].selected = document.getElementById(`chk-item-${idx}`).checked;
  updateSelectedCount();
}

function selectAllScanned(status) {
  scannedItems.forEach((it, idx) => {
    it.selected = status;
    const el = document.getElementById(`chk-item-${idx}`);
    if (el) el.checked = status;
  });
  updateSelectedCount();
}

function updateSelectedCount() {
  const count = scannedItems.filter(i => i.selected).length;
  document.getElementById("selected-count-badge").textContent = count;
}

// BƯỚC 2: Tải các tập đã chọn
async function startDownloadSelected() {
  const selected = scannedItems.filter(i => i.selected);
  if (selected.length === 0) {
    alert("Vui lòng tích chọn ít nhất 1 tập để tải!");
    return;
  }

  const platform = document.querySelector('input[name="platform"]:checked').value;
  const query = document.getElementById("input-query").value.trim();
  const max_size_mb = parseFloat(document.getElementById("select-max-size").value);
  const custom_series_title = document.getElementById("input-series-name") ? document.getElementById("input-series-name").value.trim() : "";

  logToConsole(`Bắt đầu tải ${selected.length} tập đã chọn ${custom_series_title ? `(Bộ: ${custom_series_title})` : ""}...`);
  setTaskBadge("running", `Đang tải ${selected.length} tập`);

  const btnDownload = document.getElementById("btn-download-selected");
  const btnStop = document.getElementById("btn-stop");
  btnDownload.disabled = true;
  btnStop.disabled = false;

  try {
    const res = await fetch("/api/download-selected", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        platform,
        query,
        items: selected,
        max_size_mb,
        custom_series_title: custom_series_title || undefined
      })
    });

    const data = await res.json();
    if (!res.ok) {
      alert("Lỗi tải: " + (data.detail || "Không thể khởi động tải."));
      btnDownload.disabled = false;
      btnStop.disabled = true;
      return;
    }

    currentTaskId = data.task_id;
    logToConsole(`Nhiệm vụ tải đã khởi động (ID: ${currentTaskId})`);

    if (pollInterval) clearInterval(pollInterval);
    pollInterval = setInterval(pollTaskStatus, 1500);

  } catch (err) {
    alert("Lỗi kết nối máy chủ: " + err.message);
    btnDownload.disabled = false;
    btnStop.disabled = true;
  }
}

// Poll Task Status
async function pollTaskStatus() {
  if (!currentTaskId) return;

  try {
    const res = await fetch(`/api/status/${currentTaskId}`);
    if (!res.ok) return;

    const data = await res.json();
    updateLiveLogs(data.logs || []);

    if (data.status === "completed") {
      clearInterval(pollInterval);
      setTaskBadge("completed", "Đã hoàn thành!");
      logToConsole("🎉 Toàn bộ tập phim đã được tải và xử lý xong!");
      document.getElementById("btn-download-selected").disabled = false;
      document.getElementById("btn-stop").disabled = true;
      updateStats();
      loadSeriesList();
    } else if (data.status === "stopped") {
      clearInterval(pollInterval);
      setTaskBadge("stopped", "Đã dừng");
      document.getElementById("btn-download-selected").disabled = false;
      document.getElementById("btn-stop").disabled = true;
    } else if (data.status === "failed") {
      clearInterval(pollInterval);
      setTaskBadge("failed", "Thất bại");
      document.getElementById("btn-download-selected").disabled = false;
      document.getElementById("btn-stop").disabled = true;
    }
  } catch (err) {
    console.error(err);
  }
}

async function stopCurrentTask() {
  if (!currentTaskId) return;
  try {
    await fetch(`/api/stop/${currentTaskId}`, { method: "POST" });
    logToConsole("Đã yêu cầu dừng nhiệm vụ...");
  } catch (err) {
    console.error(err);
  }
}

// Real-time Logs Console with Compact & Detailed modes
let logViewMode = "compact"; // "compact" (mặc định) hoặc "detailed"
let cachedLogs = [];

function setLogViewMode(mode) {
  logViewMode = mode;
  const btnCompact = document.getElementById("log-mode-compact");
  const btnDetailed = document.getElementById("log-mode-detailed");
  
  if (mode === "compact") {
    if (btnCompact) btnCompact.className = "px-2.5 py-0.5 rounded-md bg-indigo-600 text-white font-bold transition shadow-sm";
    if (btnDetailed) btnDetailed.className = "px-2.5 py-0.5 rounded-md text-zinc-400 hover:text-zinc-200 font-medium transition";
  } else {
    if (btnDetailed) btnDetailed.className = "px-2.5 py-0.5 rounded-md bg-indigo-600 text-white font-bold transition shadow-sm";
    if (btnCompact) btnCompact.className = "px-2.5 py-0.5 rounded-md text-zinc-400 hover:text-zinc-200 font-medium transition";
  }
  
  renderLogs();
}

function isCompactLog(line) {
  if (!line) return false;
  const l = line.toLowerCase();
  
  // Hiển thị trạng thái thành công của từng video
  if (line.includes("✓ [Tập") || line.includes("✓ Tải thành công") || line.includes("✓ Đã tải thành công") || line.includes("✓ Hoàn tất đưa lên R2")) {
    return true;
  }
  // Hiển thị trạng thái lỗi / thất bại của từng video
  if (line.includes("❌") || line.includes("✗") || l.includes("thất bại") || l.includes("lỗi khi xử lý") || l.includes("bị tiktok khóa")) {
    return true;
  }
  // Hiển thị các mốc tiến trình quan trọng (Bắt đầu, Hoàn thành, Cảnh báo dung lượng)
  if (l.includes("bắt đầu nhiệm vụ") || l.includes("bắt đầu quy trình tải") || l.includes("hoàn thành nhiệm vụ") || l.includes("hoàn thành toàn bộ") || l.includes("cảnh báo: đã chạm ngưỡng") || l.includes("đã dừng")) {
    return true;
  }
  
  return false;
}

function renderLogs() {
  const container = document.getElementById("console-logs");
  if (!container) return;
  if (!cachedLogs || cachedLogs.length === 0) {
    container.innerHTML = `<div class="text-zinc-600">// Sẵn sàng khởi động trình thu thập video...</div>`;
    return;
  }

  let displayLogs = cachedLogs;
  if (logViewMode === "compact") {
    displayLogs = cachedLogs.filter(isCompactLog);
    if (displayLogs.length === 0) {
      displayLogs = cachedLogs.slice(-6); // Nếu chưa có log tổng kết, hiển thị tạm 6 log mới nhất
    }
  }

  container.innerHTML = displayLogs.map(l => {
    let cls = "text-zinc-300";
    if (l.includes("✓")) {
      cls = "text-emerald-400 font-medium";
    } else if (l.includes("❌") || l.includes("✗") || l.toLowerCase().includes("lỗi") || l.toLowerCase().includes("thất bại")) {
      cls = "text-rose-400 font-semibold bg-rose-950/20 px-1 py-0.5 rounded border border-rose-900/30";
    } else if (l.toLowerCase().includes("bắt đầu") || l.toLowerCase().includes("hoàn thành")) {
      cls = "text-cyan-300 font-bold";
    } else if (l.toLowerCase().includes("cảnh báo") || l.includes("⚠️")) {
      cls = "text-amber-300 font-medium";
    }
    return `<div class="${cls} leading-relaxed">${escapeHtml(l)}</div>`;
  }).join("");

  container.scrollTop = container.scrollHeight;
}

function updateLiveLogs(logs) {
  if (!logs) return;
  cachedLogs = logs;
  renderLogs();
}

function logToConsole(msg) {
  const time = new Date().toLocaleTimeString();
  const line = `[${time}] ${msg}`;
  cachedLogs.push(line);
  renderLogs();
}

function clearLogs() {
  cachedLogs = [];
  renderLogs();
}

function setTaskBadge(status, text) {
  const badge = document.getElementById("task-badge");
  badge.textContent = text;
  badge.className = "text-xs px-2.5 py-1 rounded-full font-semibold ";
  if (status === "running") {
    badge.className += "bg-indigo-500/10 text-indigo-400 border border-indigo-500/20 animate-pulse";
  } else if (status === "completed") {
    badge.className += "bg-emerald-500/10 text-emerald-400 border border-emerald-500/20";
  } else if (status === "failed") {
    badge.className += "bg-red-500/10 text-red-400 border border-red-500/20";
  } else {
    badge.className += "bg-zinc-800 text-zinc-400";
  }
}

// VIEW 2: STAGING CLIPS (crawled_clips)
async function loadLibrary() {
  const container = document.getElementById("library-grid");
  container.innerHTML = `
    <div class="col-span-full py-16 text-center text-zinc-500 text-xs flex flex-col items-center gap-2">
      <div class="w-6 h-6 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin"></div>
      <span>Đang tải danh sách video...</span>
    </div>`;

  try {
    let url = "/api/library?limit=200";
    if (currentFilter !== "ALL") {
      url += `&status=${currentFilter}`;
    }
    if (currentSeriesFilter) {
      url += `&series_title=${encodeURIComponent(currentSeriesFilter)}`;
    }
    const res = await fetch(url);
    libraryClips = await res.json();

    if (!libraryClips || libraryClips.length === 0) {
      container.innerHTML = `
        <div class="col-span-full py-16 text-center text-zinc-500 text-xs flex flex-col items-center gap-2">
          <i data-lucide="film" class="w-10 h-10 text-zinc-600"></i>
          <span>Chưa có clip nào trong bảng Staging phù hợp bộ lọc.</span>
        </div>`;
      lucide.createIcons();
      return;
    }

    let html = "";
    let failedCount = 0;

    libraryClips.forEach(c => {
      const isFailed = c.status === "FAILED";
      if (isFailed) failedCount++;
      const isR2 = (c.status === "UPLOADED" || !!c.storage_video_key) && !!c.r2_url;
      const isSynced = c.status === "SYNCED";

      let statusBadge = "";
      if (isFailed) {
        statusBadge = `<span class="bg-rose-500/20 text-rose-300 border border-rose-500/30 text-[10px] font-bold px-2 py-0.5 rounded-full flex items-center gap-1"><i data-lucide="alert-triangle" class="w-3 h-3 text-rose-400"></i> Bị lỗi / Chưa tải</span>`;
      } else if (isR2) {
        statusBadge = `<span class="bg-cyan-500/20 text-cyan-300 border border-cyan-500/30 text-[10px] font-bold px-2 py-0.5 rounded-full flex items-center gap-1"><i data-lucide="cloud-check" class="w-3 h-3"></i> Cloudflare R2</span>`;
      } else if (isSynced) {
        statusBadge = `<span class="bg-purple-500/20 text-purple-300 border border-purple-500/30 text-[10px] font-bold px-2 py-0.5 rounded-full">Đã đồng bộ App</span>`;
      } else {
        statusBadge = `<span class="bg-amber-500/20 text-amber-300 border border-amber-500/30 text-[10px] font-bold px-2 py-0.5 rounded-full">Chưa lên R2</span>`;
      }

      const epLabel = c.episode_number ? `Tập ${c.episode_number}` : "";
      const posterSrc = c.r2_poster_url || c.local_poster_path;
      const cardBorder = isFailed ? "border-rose-900/60 bg-rose-950/20" : "border-zinc-800 bg-zinc-900";

      let metaObj = {};
      try {
        metaObj = typeof c.metadata === "string" ? JSON.parse(c.metadata) : (c.metadata || {});
      } catch(e) {}
      const errorMsg = metaObj.error || "Không bắt được video stream";

      html += `
        <div class="${cardBorder} border hover:border-zinc-700 rounded-2xl overflow-hidden flex flex-col shadow-lg transition">
          <div class="relative aspect-video bg-black flex items-center justify-center">
            ${posterSrc ? `<img src="${posterSrc}" class="w-full h-full object-cover">` : `<div class="w-full h-full bg-zinc-950 flex items-center justify-center text-zinc-600"><i data-lucide="video" class="w-8 h-8"></i></div>`}
            <div class="absolute top-2 left-2 flex gap-1.5">${statusBadge}</div>
            <div class="absolute bottom-2 right-2 bg-black/80 text-zinc-200 text-[10px] font-mono px-1.5 py-0.5 rounded">
              ${formatDuration(c.duration_seconds)}
            </div>
            ${epLabel ? `<div class="absolute bottom-2 left-2 ${isFailed ? 'bg-rose-600' : 'bg-indigo-600'} text-white text-[10px] font-bold px-2 py-0.5 rounded">${epLabel}</div>` : ""}
          </div>

          <div class="p-3.5 flex flex-col gap-2 flex-1">
            <h3 class="text-xs font-bold text-zinc-200 line-clamp-2" title="${c.title}">${c.title}</h3>
            <div class="flex items-center gap-1 text-[11px] text-zinc-400">
              <i data-lucide="folder" class="w-3 h-3 text-indigo-400 flex-shrink-0"></i>
              <span class="truncate font-medium">${c.series_title || c.platform}</span>
            </div>

            ${isFailed ? `
              <div class="text-[10px] text-rose-400 bg-rose-950/60 p-2 rounded border border-rose-800/40">
                <span class="font-bold">Lý do lỗi:</span> ${escapeHtml(errorMsg)}
              </div>
            ` : c.storage_video_key ? `
              <div class="text-[10px] font-mono text-cyan-400/80 bg-zinc-950 p-1.5 rounded truncate" title="${c.storage_video_key}">R2: ${c.storage_video_key}</div>
            ` : ""}

            <div class="mt-auto pt-2 border-t border-zinc-800/80 flex items-center justify-between gap-1.5">
              ${isFailed ? `
                <a href="${c.source_url}" target="_blank" class="flex-1 bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-[11px] font-medium py-1.5 rounded-lg flex items-center justify-center gap-1 transition">
                  <i data-lucide="external-link" class="w-3 h-3"></i> Link gốc
                </a>
              ` : isR2 ? `
                <button onclick="copyR2Link('${c.r2_url}')" class="flex-1 bg-cyan-950/80 hover:bg-cyan-900 text-cyan-300 border border-cyan-800/50 text-[11px] font-medium py-1.5 rounded-lg flex items-center justify-center gap-1 transition">
                  <i data-lucide="copy" class="w-3 h-3"></i> Copy Link R2
                </button>
                <button onclick="playClip('${c.id}', '${escapeHtml(c.title)}', '${c.r2_url}')" class="bg-indigo-600 hover:bg-indigo-500 text-white p-1.5 rounded-lg flex items-center gap-1 text-xs font-semibold" title="Phát trực tiếp từ R2">
                  <i data-lucide="play" class="w-4 h-4 fill-white"></i>
                </button>
              ` : `
                <button onclick="uploadClipToR2('${c.id}')" class="flex-1 bg-indigo-600 hover:bg-indigo-500 text-white text-[11px] font-semibold py-1.5 rounded-lg flex items-center justify-center gap-1 transition">
                  <i data-lucide="cloud-upload" class="w-3 h-3"></i> Tải lên R2
                </button>
                ${c.file_exists ? `
                  <button onclick="playClip('${c.id}', '${escapeHtml(c.title)}', '/api/video/${c.external_id}')" class="bg-zinc-800 hover:bg-zinc-700 text-zinc-200 p-1.5 rounded-lg" title="Xem cục bộ">
                    <i data-lucide="play" class="w-4 h-4"></i>
                  </button>
                ` : ""}
              `}
            </div>
          </div>
        </div>
      `;
    });

    container.innerHTML = html;

    // Cập nhật nút Retry các tập lỗi
    const retryBtn = document.getElementById("btn-retry-failed");
    if (retryBtn) {
      if (failedCount > 0) {
        retryBtn.classList.remove("hidden");
        document.getElementById("failed-badge-count").textContent = failedCount;
      } else {
        retryBtn.classList.add("hidden");
      }
    }

    // Cập nhật nút Xóa bộ phim đang chọn
    const delBtn = document.getElementById("btn-delete-series");
    if (delBtn) {
      if (currentSeriesFilter) {
        delBtn.classList.remove("hidden");
      } else {
        delBtn.classList.add("hidden");
      }
    }

    lucide.createIcons();
  } catch (err) {
    container.innerHTML = `<div class="col-span-full py-8 text-center text-red-400 text-xs">Lỗi tải danh sách: ${err.message}</div>`;
  }
}

function filterClips(status) {
  currentFilter = status;
  const btnAll = document.getElementById("filter-btn-all");
  const btnUp = document.getElementById("filter-btn-uploaded");
  const btnFet = document.getElementById("filter-btn-fetched");
  const btnFailed = document.getElementById("filter-btn-failed");

  const activeCls = "px-3 py-1 rounded-lg bg-indigo-600 text-white font-medium";
  const inactiveCls = "px-3 py-1 rounded-lg text-zinc-400 hover:text-zinc-200 font-medium";

  btnAll.className = inactiveCls;
  btnUp.className = inactiveCls;
  btnFet.className = inactiveCls;
  if (btnFailed) btnFailed.className = inactiveCls;

  if (status === "ALL") btnAll.className = activeCls;
  else if (status === "UPLOADED") btnUp.className = activeCls;
  else if (status === "FETCHED") btnFet.className = activeCls;
  else if (status === "FAILED" && btnFailed) btnFailed.className = activeCls;

  loadLibrary();
}

// Upload Clip to R2
async function uploadClipToR2(clipId) {
  try {
    logToConsole(`Đang đẩy clip [${clipId.substring(0,8)}] lên Cloudflare R2...`);
    const res = await fetch(`/api/r2/upload/${clipId}`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) {
      alert("Lỗi upload R2: " + (data.detail || "Thất bại"));
      return;
    }
    logToConsole(`✓ Đã đưa lên R2 thành công: ${data.result.video_url}`);
    loadLibrary();
    updateStats();
  } catch (err) {
    alert("Lỗi upload: " + err.message);
  }
}

// Upload all un-uploaded clips
async function uploadAllUnUploaded() {
  const unUploaded = libraryClips.filter(c => c.status !== "UPLOADED");
  if (unUploaded.length === 0) {
    alert("Tất cả các video đã được tải lên Cloudflare R2 rồi!");
    return;
  }

  if (!confirm(`Bạn có chắc muốn đẩy ${unUploaded.length} video chưa lên R2 lên Cloudflare không?`)) {
    return;
  }

  const ids = unUploaded.map(c => c.id);
  try {
    const res = await fetch("/api/r2/upload-batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clip_ids: ids })
    });
    const data = await res.json();
    alert(data.message || "Đang xử lý tải lên...");
    setTimeout(loadLibrary, 3000);
  } catch (err) {
    alert("Lỗi: " + err.message);
  }
}

function copyR2Link(url) {
  if (!url) return;
  navigator.clipboard.writeText(url).then(() => {
    alert("✓ Đã copy link CDN Cloudflare R2:\n" + url);
  });
}

function playClip(id, title, url) {
  const modal = document.getElementById("video-modal");
  const player = document.getElementById("modal-video-player");
  document.getElementById("modal-video-title").textContent = title;
  
  const isCloud = url && url.startsWith("http");
  document.getElementById("modal-video-meta").innerHTML = `
    <span class="font-mono text-zinc-400">ID: ${id}</span>
    ${isCloud ? `<span class="ml-2 px-2 py-0.5 rounded text-[10px] font-bold bg-cyan-500/20 text-cyan-300 border border-cyan-500/30">Phát trực tiếp từ Cloudflare R2 CDN</span>` : `<span class="ml-2 px-2 py-0.5 rounded text-[10px] font-bold bg-amber-500/20 text-amber-300">Phát từ file cục bộ</span>`}
  `;
  
  const copyBtn = document.getElementById("modal-copy-r2-btn");
  if (isCloud) {
    copyBtn.style.display = "inline-block";
    copyBtn.onclick = () => copyR2Link(url);
  } else {
    copyBtn.style.display = "none";
  }

  player.src = url;
  modal.classList.remove("hidden");
  player.play();
}

function closeModal() {
  const modal = document.getElementById("video-modal");
  const player = document.getElementById("modal-video-player");
  player.pause();
  player.src = "";
  modal.classList.add("hidden");
}

// R2 MODAL & CONFIG
async function openR2Modal() {
  const modal = document.getElementById("r2-modal");
  modal.classList.remove("hidden");
  document.getElementById("r2-test-result").classList.add("hidden");

  try {
    const res = await fetch("/api/r2/config");
    const cfg = await res.json();
    document.getElementById("cfg-r2-bucket").value = cfg.bucket_name || "ai-films-storage";
    document.getElementById("cfg-r2-public-domain").value = cfg.public_domain || "";
    document.getElementById("cfg-r2-account-id").value = cfg.account_id || "";
    document.getElementById("cfg-r2-access-key").value = cfg.access_key_id || "";
    document.getElementById("cfg-r2-secret-key").value = "";
  } catch (err) {
    console.error(err);
  }
}

function closeR2Modal() {
  document.getElementById("r2-modal").classList.add("hidden");
}

async function testR2Connection() {
  const resultDiv = document.getElementById("r2-test-result");
  resultDiv.className = "p-2.5 rounded-xl text-[11px] font-mono bg-zinc-950 border border-zinc-800 text-zinc-400";
  resultDiv.textContent = "Đang kiểm tra kết nối...";
  resultDiv.classList.remove("hidden");

  try {
    const res = await fetch("/api/r2/test", { method: "POST" });
    const data = await res.json();
    if (data.success) {
      resultDiv.className = "p-2.5 rounded-xl text-[11px] font-mono bg-emerald-950/40 border border-emerald-500/40 text-emerald-300";
      resultDiv.textContent = `✓ ${data.message}`;
    } else {
      resultDiv.className = "p-2.5 rounded-xl text-[11px] font-mono bg-red-950/40 border border-red-500/40 text-red-300";
      resultDiv.textContent = `✗ ${data.message || data.error}`;
    }
  } catch (err) {
    resultDiv.className = "p-2.5 rounded-xl text-[11px] font-mono bg-red-950/40 border border-red-500/40 text-red-300";
    resultDiv.textContent = `✗ Lỗi mạng: ${err.message}`;
  }
}

async function saveR2Settings() {
  const bucket = document.getElementById("cfg-r2-bucket").value.trim();
  const domain = document.getElementById("cfg-r2-public-domain").value.trim();
  const accId = document.getElementById("cfg-r2-account-id").value.trim();
  const accKey = document.getElementById("cfg-r2-access-key").value.trim();
  const secKey = document.getElementById("cfg-r2-secret-key").value.trim();

  const payload = {
    bucket_name: bucket,
    public_domain: domain,
    account_id: accId,
    access_key_id: accKey
  };
  if (secKey) payload.secret_access_key = secKey;

  try {
    const res = await fetch("/api/r2/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (res.ok) {
      alert("✓ Đã lưu cấu hình Cloudflare R2 thành công!");
      closeR2Modal();
    } else {
      alert("Lỗi lưu cấu hình: " + (data.detail || "Thất bại"));
    }
  } catch (err) {
    alert("Lỗi: " + err.message);
  }
}

// Dọn dẹp ổ cứng: Xóa toàn bộ video local đã lưu
async function cleanLocalCache() {
  if (!confirm("Hành động này sẽ xóa các file video tạm (.mp4) trong thư mục downloads cục bộ để giải phóng hoàn toàn dung lượng ổ cứng.\n\nCác video đã tải lên Cloudflare R2 vẫn được lưu trữ an toàn trên đám mây và phát trực tiếp bình thường.\n\nBạn có muốn tiếp tục?")) {
    return;
  }
  try {
    const res = await fetch("/api/cache/clean-local", { method: "POST" });
    const data = await res.json();
    if (res.ok) {
      alert(`✓ Đã dọn dẹp xong!\n- Đã xóa: ${data.deleted_count} file video cục bộ.\n- Đã giải phóng: ${data.freed_mb} MB ổ cứng.`);
      logToConsole(`✓ Đã dọn dẹp: xóa ${data.deleted_count} video cục bộ, giải phóng ${data.freed_mb} MB.`);
      updateStats();
      loadLibrary();
    } else {
      alert("Lỗi khi dọn dẹp: " + (data.detail || "Không thành công"));
    }
  } catch (err) {
    alert("Lỗi kết nối: " + err.message);
  }
}

// Quản lý Bộ Phim (Series List)
async function loadSeriesList() {
  try {
    const res = await fetch("/api/series");
    const seriesList = await res.json();

    // 1. Cập nhật dropdown chọn bộ phim ở Bước 2
    const selectStep2 = document.getElementById("select-existing-series");
    if (selectStep2) {
      const currentVal = selectStep2.value;
      let html = `<option value="">-- Chọn bộ phim đã có trong database --</option>`;
      seriesList.forEach(s => {
        const count = s.episode_count || s.total_episodes || 1;
        html += `<option value="${escapeHtml(s.series_title)}">${escapeHtml(s.series_title)} (${count} tập - ${s.platform})</option>`;
      });
      selectStep2.innerHTML = html;
      selectStep2.value = currentVal;
    }

    // 2. Cập nhật dropdown lọc bộ phim ở tab Kho Video
    const selectFilter = document.getElementById("library-series-filter");
    if (selectFilter) {
      let html = `<option value="">-- Tất cả bộ phim (${seriesList.length}) --</option>`;
      seriesList.forEach(s => {
        const count = s.episode_count || s.total_episodes || 1;
        const isSel = s.series_title === currentSeriesFilter ? "selected" : "";
        html += `<option value="${escapeHtml(s.series_title)}" ${isSel}>${escapeHtml(s.series_title)} (${count} tập)</option>`;
      });
      selectFilter.innerHTML = html;
    }
  } catch (err) {
    console.error("Lỗi khi tải danh sách bộ phim:", err);
  }
}

function onSelectExistingSeries() {
  const select = document.getElementById("select-existing-series");
  const input = document.getElementById("input-series-name");
  if (select && input && select.value) {
    input.value = select.value;
    logToConsole(`Đã chọn gán tập tải về vào bộ: "${select.value}"`);
  }
}

function onFilterSeriesChange() {
  const select = document.getElementById("library-series-filter");
  if (select) {
    currentSeriesFilter = select.value;
    loadLibrary();
  }
}

// Quản lý TikTok Auth
async function checkTikTokAuth() {
  const dot = document.getElementById("tiktok-auth-dot");
  const label = document.getElementById("tiktok-auth-label");
  const btnLogin = document.getElementById("btn-tiktok-login");
  const btnLogout = document.getElementById("btn-tiktok-logout");
  const alertBanner = document.getElementById("tiktok-login-alert");

  try {
    const res = await fetch("/api/tiktok/auth-status");
    const data = await res.json();
    isTikTokLoggedIn = data.logged_in;

    if (data.logged_in) {
      if (dot) dot.className = "w-2 h-2 rounded-full bg-emerald-500";
      if (label) label.textContent = data.username ? `@${data.username}` : "TikTok: Đã kết nối";
      if (btnLogin) {
        btnLogin.innerHTML = `<i data-lucide="refresh-cw" class="w-3 h-3"></i> Đổi nick`;
        btnLogin.className = "ml-1 bg-zinc-800 hover:bg-zinc-700 text-zinc-300 font-medium px-2 py-0.5 rounded text-[11px] flex items-center gap-1 transition";
      }
      if (btnLogout) btnLogout.classList.remove("hidden");
      if (alertBanner) alertBanner.classList.add("hidden");
    } else {
      if (dot) dot.className = "w-2 h-2 rounded-full bg-rose-500 animate-pulse";
      if (label) label.textContent = "Chưa kết nối TikTok";
      if (btnLogin) {
        btnLogin.innerHTML = `<i data-lucide="log-in" class="w-3 h-3"></i> Đăng nhập`;
        btnLogin.className = "ml-1 bg-rose-600 hover:bg-rose-500 text-white font-bold px-2 py-0.5 rounded text-[11px] flex items-center gap-1 transition";
      }
      if (btnLogout) btnLogout.classList.add("hidden");
      
      const isTikTokPlatform = document.querySelector('input[name="platform"]:checked')?.value === "tiktok";
      if (alertBanner && isTikTokPlatform) {
        alertBanner.classList.remove("hidden");
      }
    }
    lucide.createIcons();
  } catch (err) {
    console.error("Lỗi kiểm tra TikTok auth:", err);
  }
}

function openTikTokModal() {
  const modal = document.getElementById("tiktok-modal");
  if (modal) modal.classList.remove("hidden");
}

function closeTikTokModal() {
  const modal = document.getElementById("tiktok-modal");
  if (modal) modal.classList.add("hidden");
}

async function extractFromChrome() {
  const btn = document.getElementById("btn-extract-chrome");
  const msg = document.getElementById("extract-chrome-msg");
  if (btn) btn.disabled = true;
  if (msg) {
    msg.className = "p-2.5 rounded-xl text-[11px] bg-zinc-900 border border-zinc-800 text-zinc-300";
    msg.textContent = "⏳ Đang quét và giải mã cookie TikTok từ các profile Chrome...";
    msg.classList.remove("hidden");
  }

  try {
    const res = await fetch("/api/tiktok/extract-from-chrome", { method: "POST" });
    const data = await res.json();
    if (data.success) {
      if (msg) {
        msg.className = "p-2.5 rounded-xl text-[11px] bg-emerald-950/40 border border-emerald-500/40 text-emerald-300";
        msg.textContent = data.message;
      }
      checkTikTokAuth();
      setTimeout(closeTikTokModal, 2000);
    } else if (data.error === "CHROME_LOCKED") {
      if (msg) {
        msg.className = "p-2.5 rounded-xl text-[11px] bg-amber-950/40 border border-amber-500/40 text-amber-200 leading-relaxed";
        msg.innerHTML = `⚠️ <b>Trình duyệt Google Chrome đang mở và khóa file Cookie.</b><br/>
👉 <b>Cách 1 (Khuyên dùng):</b> Bạn chỉ cần bấm <b>X tắt (đóng) cửa sổ Google Chrome</b> lại trong 3 giây rồi bấm lại nút này, tool sẽ tự động đọc sạch Cookie TikTok của bạn!<br/>
👉 <b>Cách 2:</b> Hoặc copy giá trị <b>sessionid</b> dán vào ô bên dưới (không cần đóng Chrome).`;
      }
    } else {
      if (msg) {
        msg.className = "p-2.5 rounded-xl text-[11px] bg-red-950/40 border border-red-500/40 text-red-300";
        msg.textContent = data.message || "Không thể trích xuất cookie.";
      }
    }
  } catch (err) {
    if (msg) {
      msg.className = "p-2.5 rounded-xl text-[11px] bg-red-950/40 border border-red-500/40 text-red-300";
      msg.textContent = "Lỗi kết nối: " + err.message;
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function savePastedCookie() {
  const input = document.getElementById("input-cookie-paste");
  const val = input ? input.value.trim() : "";
  if (!val) {
    alert("Vui lòng dán chuỗi cookie hoặc giá trị sessionid!");
    return;
  }

  try {
    const res = await fetch("/api/tiktok/import-cookie", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cookie_string: val })
    });
    const data = await res.json();
    if (data.success) {
      alert("✓ " + data.message);
      if (input) input.value = "";
      closeTikTokModal();
      checkTikTokAuth();
    } else {
      alert("Lỗi: " + (data.message || "Không lưu được cookie"));
    }
  } catch (err) {
    alert("Lỗi kết nối: " + err.message);
  }
}

async function startTikTokLogin() {
  alert("Cửa sổ trình duyệt Chrome sẽ mở ra ngay bây giờ.\n\n👉 Bạn hãy quét mã QR trên ứng dụng TikTok điện thoại hoặc đăng nhập bằng tài khoản của bạn.\n\nSau khi đăng nhập xong, tool sẽ tự động lưu cookie và đóng cửa sổ Chrome lại!");
  logToConsole("Đang mở trình duyệt để người dùng đăng nhập TikTok...");

  try {
    const res = await fetch("/api/tiktok/login", { method: "POST" });
    let data;
    try {
      data = await res.json();
    } catch (parseErr) {
      const errText = await res.text().catch(() => "");
      throw new Error(`Lỗi máy chủ (${res.status}): ${errText || "Không thể đọc phản hồi"}`);
    }

    if (data.success) {
      alert(`🎉 ${data.message}`);
      logToConsole(`✓ ${data.message}`);
    } else {
      alert(data.message || "Đăng nhập không thành công.");
      logToConsole(`⚠️ ${data.message}`);
    }
  } catch (err) {
    alert("Lỗi khi mở cửa sổ đăng nhập: " + err.message);
  } finally {
    checkTikTokAuth();
  }
}

async function logoutTikTok() {
  if (!confirm("Bạn có chắc muốn đăng xuất tài khoản TikTok và xóa cookie đã lưu?")) return;
  try {
    await fetch("/api/tiktok/logout", { method: "POST" });
    alert("Đã xóa cookie TikTok.");
    checkTikTokAuth();
  } catch (err) {
    alert("Lỗi: " + err.message);
  }
}

async function retryFailedEpisodes() {
  let seriesToRetry = currentSeriesFilter;
  if (!seriesToRetry) {
    const failed = libraryClips.find(c => c.status === "FAILED");
    if (failed) seriesToRetry = failed.series_title;
  }

  if (!seriesToRetry) {
    alert("Vui lòng chọn bộ phim có tập lỗi từ danh sách dropdown.");
    return;
  }

  if (!confirm(`Bạn có muốn tải lại toàn bộ các tập bị thiếu/lỗi của bộ: "${seriesToRetry}" không?`)) {
    return;
  }

  try {
    logToConsole(`Đang khởi động tải lại các tập bị thiếu của bộ '${seriesToRetry}'...`);
    const res = await fetch("/api/series/retry-failed", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ series_title: seriesToRetry })
    });
    const data = await res.json();
    if (!res.ok) {
      alert(data.detail || "Không thể tải lại");
      return;
    }

    currentTaskId = data.task_id;
    switchMainTab("crawl");
    setTaskBadge("running", `Đang tải lại ${data.retry_count} tập`);
    if (pollInterval) clearInterval(pollInterval);
    pollInterval = setInterval(pollTaskStatus, 1500);
  } catch (err) {
    alert("Lỗi: " + err.message);
  }
}

async function deleteCurrentSeries() {
  if (!currentSeriesFilter) return;
  if (!confirm(`CẢNH BÁO: Bạn có chắc chắn muốn xóa toàn bộ thông tin bộ phim "${currentSeriesFilter}" khỏi cơ sở dữ liệu?`)) {
    return;
  }

  try {
    const res = await fetch("/api/series/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ series_title: currentSeriesFilter })
    });
    const data = await res.json();
    alert(`Đã xóa thành công ${data.deleted_count} tập của bộ phim "${currentSeriesFilter}".`);
    currentSeriesFilter = "";
    loadSeriesList();
    loadLibrary();
    updateStats();
  } catch (err) {
    alert("Lỗi khi xóa: " + err.message);
  }
}

// Auto-detect platform on paste
document.addEventListener("DOMContentLoaded", () => {
  const inputQuery = document.getElementById("input-query");
  if (inputQuery) {
    inputQuery.addEventListener("input", (e) => {
      const val = e.target.value.trim().toLowerCase();
      if (val.includes("tiktok.com")) {
        const tiktokRadio = document.querySelector('input[name="platform"][value="tiktok"]');
        if (tiktokRadio && !tiktokRadio.checked) {
          tiktokRadio.checked = true;
          tiktokRadio.dispatchEvent(new Event("change"));
        }
      } else if (val.includes("youtube.com") || val.includes("youtu.be")) {
        const ytRadio = document.querySelector('input[name="platform"][value="youtube"]');
        if (ytRadio && !ytRadio.checked) {
          ytRadio.checked = true;
          ytRadio.dispatchEvent(new Event("change"));
        }
      }
    });
  }

  document.querySelectorAll('input[name="platform"]').forEach(radio => {
    radio.addEventListener('change', (e) => {
      const input = document.getElementById("input-query");
      const label = document.getElementById("query-label");
      const alertBanner = document.getElementById("tiktok-login-alert");

      if (e.target.value === "tiktok") {
        setMode("playlist");
        if (label) label.textContent = "2. Link tập phim TikTok Drama (Tự động cào trọn bộ)";
        if (input) input.placeholder = "Dán link bất kỳ một tập trong chuỗi Drama TikTok...";
        if (alertBanner && !isTikTokLoggedIn) alertBanner.classList.remove("hidden");
      } else {
        setMode("playlist");
        if (label) label.textContent = "2. Đường dẫn (URL) Playlist / Kênh hoặc từ khóa";
        if (input) input.placeholder = "Dán link playlist, kênh YouTube hoặc nhập từ khóa...";
        if (alertBanner) alertBanner.classList.add("hidden");
      }
    });
  });

  updateStats();
  loadSeriesList();
  checkTikTokAuth();
});

// Helpers
function formatDuration(sec) {
  if (!sec) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s < 10 ? '0' : ''}${s}`;
}

function escapeHtml(text) {
  return (text || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
