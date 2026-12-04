(() => {
  'use strict';

  const DEFAULT_CONFIG = {
    repo: 'quanganh296/Hutao',
    branch: 'gallery-data',
    token: '',
  };

  const QUOTES = [
    '“Bướm đỏ bay lượn giữa ánh trăng — lưu giữ từng khoảnh khắc tuyệt đẹp của Đường chủ.”',
    '“Khách quý ghé thăm Vãng Sinh Đường? Mua một tặng một nhé — à không, ngắm ảnh Hu Tao miễn phí!”',
    '“Khi mặt trời lặn và ngọn lửa đỏ bùng lên, mọi bức ảnh Hu Tao mới nhất sẽ tự động hiện diện tại đây.”',
    '“Aiya~ Đừng quên dùng dấu chấm trắng để gom thêm ảnh Hu Tao siêu nét vào bộ sưu tập nha!”',
  ];

  const POLL_INTERVAL_MS = 20000;
  const FAVORITES_KEY = 'hutao_gallery_favorites_v1';
  const CONFIG_KEY = 'hutao_gallery_config_v1';

  const state = {
    config: loadConfig(),
    images: [],
    filtered: [],
    favorites: loadFavorites(),
    filter: 'all',
    sort: 'newest',
    layout: 'masonry',
    search: '',
    currentRefSha: null,
    refEtag: null,
    knownIds: new Set(),
    firstLoadDone: false,
    lbIndex: -1,
    zoom: 1,
    panX: 0,
    panY: 0,
    isDragging: false,
    dragStartX: 0,
    dragStartY: 0,
    slideshowTimer: null,
    effectsEnabled: true,
    isFetching: false,
  };

  // DOM References
  const el = {
    blossomCanvas: document.getElementById('blossomCanvas'),
    syncDot: document.getElementById('syncDot'),
    syncLabel: document.getElementById('syncLabel'),
    btnRefresh: document.getElementById('btnRefresh'),
    btnRandom: document.getElementById('btnRandom'),
    btnEffects: document.getElementById('btnEffects'),
    btnGuide: document.getElementById('btnGuide'),
    btnSettings: document.getElementById('btnSettings'),
    heroQuote: document.getElementById('heroQuote'),
    statCount: document.getElementById('statCount'),
    statFavs: document.getElementById('statFavs'),
    statSize: document.getElementById('statSize'),
    statUpdated: document.getElementById('statUpdated'),
    searchInput: document.getElementById('searchInput'),
    sortSelect: document.getElementById('sortSelect'),
    filterPills: document.querySelectorAll('.filter-pills .pill'),
    layoutBtns: document.querySelectorAll('.layout-toggle .layout-btn'),
    loadingState: document.getElementById('loadingState'),
    emptyState: document.getElementById('emptyState'),
    emptyTitle: document.getElementById('emptyTitle'),
    emptyDesc: document.getElementById('emptyDesc'),
    gallery: document.getElementById('gallery'),
    lightbox: document.getElementById('lightbox'),
    lbBackdrop: document.getElementById('lbBackdrop'),
    lbStage: document.getElementById('lbStage'),
    lbImage: document.getElementById('lbImage'),
    lbSpinner: document.getElementById('lbSpinner'),
    lbCounter: document.getElementById('lbCounter'),
    lbFilename: document.getElementById('lbFilename'),
    lbDetails: document.getElementById('lbDetails'),
    lbSourceLink: document.getElementById('lbSourceLink'),
    lbPrev: document.getElementById('lbPrev'),
    lbNext: document.getElementById('lbNext'),
    lbClose: document.getElementById('lbClose'),
    lbZoomIn: document.getElementById('lbZoomIn'),
    lbZoomOut: document.getElementById('lbZoomOut'),
    lbZoomReset: document.getElementById('lbZoomReset'),
    lbZoomLabel: document.getElementById('lbZoomLabel'),
    lbFav: document.getElementById('lbFav'),
    lbCopy: document.getElementById('lbCopy'),
    lbDownload: document.getElementById('lbDownload'),
    lbSlideshow: document.getElementById('lbSlideshow'),
    guideModal: document.getElementById('guideModal'),
    settingsModal: document.getElementById('settingsModal'),
    cfgRepo: document.getElementById('cfgRepo'),
    cfgBranch: document.getElementById('cfgBranch'),
    cfgToken: document.getElementById('cfgToken'),
    cfgSave: document.getElementById('cfgSave'),
    cfgReset: document.getElementById('cfgReset'),
    toastContainer: document.getElementById('toastContainer'),
  };

  function loadConfig() {
    try {
      const saved = JSON.parse(localStorage.getItem(CONFIG_KEY) || '{}');
      return { ...DEFAULT_CONFIG, ...saved };
    } catch {
      return { ...DEFAULT_CONFIG };
    }
  }

  function saveConfig(cfg) {
    state.config = { ...DEFAULT_CONFIG, ...cfg };
    localStorage.setItem(CONFIG_KEY, JSON.stringify(state.config));
  }

  function loadFavorites() {
    try {
      return new Set(JSON.parse(localStorage.getItem(FAVORITES_KEY) || '[]'));
    } catch {
      return new Set();
    }
  }

  function saveFavorites() {
    localStorage.setItem(FAVORITES_KEY, JSON.stringify([...state.favorites]));
    el.statFavs.textContent = String(
      state.images.filter((img) => state.favorites.has(img.id)).length
    );
  }

  function toast(message, duration = 3600) {
    const item = document.createElement('div');
    item.className = 'toast';
    item.textContent = message;
    el.toastContainer.appendChild(item);
    setTimeout(() => {
      item.style.opacity = '0';
      item.style.transform = 'translateX(16px)';
      item.style.transition = 'all 0.25s ease';
      setTimeout(() => item.remove(), 260);
    }, duration);
  }

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB'];
    let i = 0;
    let val = bytes;
    while (val >= 1024 && i < units.length - 1) {
      val /= 1024;
      i++;
    }
    return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
  }

  function formatDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString('vi-VN', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  }

  function encodeRepoPath(relPath) {
    return relPath
      .split('/')
      .map((seg) => encodeURIComponent(seg))
      .join('/');
  }

  function buildMediaUrls(relPath, ref) {
    const cleanRel = relPath.replace(/^\/+/, '');
    const encoded = encodeRepoPath(cleanRel);
    const { repo } = state.config;
    const rawUrl = `https://raw.githubusercontent.com/${repo}/${ref}/${encoded}`;
    const cdnUrl = `https://cdn.jsdelivr.net/gh/${repo}@${ref}/${encoded}`;
    // Use raw.githubusercontent.com with commit SHA first (always instant, zero CDN lag), fallback to jsDelivr
    return { primary: rawUrl, fallback: cdnUrl };
  }

  function setSyncStatus(mode, text) {
    el.syncDot.className = `sync-dot ${mode}`;
    el.syncLabel.textContent = text;
  }

  function buildAuthHeaders(extra = {}) {
    const headers = { ...extra };
    if (state.config.token) {
      headers.Authorization = `Bearer ${state.config.token.trim()}`;
    }
    return headers;
  }

  async function fetchLiveBranchSha() {
    const { repo, branch } = state.config;
    const url = `https://api.github.com/repos/${repo}/git/refs/heads/${encodeURIComponent(branch)}`;
    const headers = buildAuthHeaders();
    if (state.refEtag) {
      headers['If-None-Match'] = state.refEtag;
    }

    const res = await fetch(url, { headers, cache: 'no-store' });
    if (res.status === 304) {
      return { unchanged: true, sha: state.currentRefSha };
    }
    if (res.status === 404) {
      return { notFound: true, sha: null };
    }
    if (!res.ok) {
      throw new Error(`GitHub API ${res.status}`);
    }
    const etag = res.headers.get('ETag');
    if (etag) state.refEtag = etag;
    const data = await res.json();
    const sha = data?.object?.sha || null;
    return { unchanged: false, sha };
  }

  async function fetchManifestByRef(ref) {
    const { repo } = state.config;
    const isBranchName = ref === state.config.branch;
    const cacheBust = isBranchName ? `?ts=${Date.now()}` : '';
    const url = `https://raw.githubusercontent.com/${repo}/${ref}/manifest.json${cacheBust}`;
    const res = await fetch(url, { cache: 'no-store' });
    if (!res.ok) {
      throw new Error(`Manifest HTTP ${res.status}`);
    }
    return res.json();
  }

  async function fetchContentsFallback() {
    const { repo, branch } = state.config;
    const url = `https://api.github.com/repos/${repo}/contents/images?ref=${encodeURIComponent(branch)}`;
    const res = await fetch(url, { headers: buildAuthHeaders(), cache: 'no-store' });
    if (!res.ok) return null;
    const items = await res.json();
    if (!Array.isArray(items)) return null;
    const imgExts = /\.(png|jpe?g|webp|gif|bmp|avif)$/i;
    return {
      updated_at: new Date().toISOString(),
      images: items
        .filter((f) => f.type === 'file' && imgExts.test(f.name))
        .map((f) => ({
          id: f.sha || f.name,
          filename: f.name,
          path: f.path,
          thumb: f.path,
          width: 0,
          height: 0,
          size: f.size || 0,
          added_at: '',
          dominant_color: '#22141a',
        })),
    };
  }

  function normalizeImages(manifest, ref) {
    const rawList = Array.isArray(manifest?.images) ? manifest.images : [];
    return rawList.map((item) => {
      const fullPath = item.path || `images/${item.filename}`;
      const thumbPath = item.thumb || fullPath;
      const fullUrls = buildMediaUrls(fullPath, ref);
      const thumbUrls = buildMediaUrls(thumbPath, ref);
      return {
        id: item.id || item.sha256 || item.filename,
        filename: item.filename || fullPath.split('/').pop(),
        width: Number(item.width) || 0,
        height: Number(item.height) || 0,
        size: Number(item.size) || 0,
        added_at: item.added_at || '',
        source_url: item.source_url || '',
        dominant_color: item.dominant_color || '#22141a',
        fullUrl: fullUrls.primary,
        fullFallbackUrl: fullUrls.fallback,
        thumbUrl: thumbUrls.primary,
        thumbFallbackUrl: thumbUrls.fallback,
      };
    });
  }

  async function syncGallery({ manual = false } = {}) {
    if (state.isFetching) return;
    state.isFetching = true;
    if (manual) {
      el.btnRefresh.classList.add('spinning');
      setSyncStatus('', 'Đang kiểm tra ảnh mới...');
    }

    try {
      let ref = state.config.branch;
      let manifest = null;

      try {
        const refInfo = await fetchLiveBranchSha();
        if (refInfo.unchanged && state.firstLoadDone && !manual) {
          setSyncStatus('live', `Live • ${state.images.length} ảnh`);
          return;
        }
        if (refInfo.notFound) {
          state.images = [];
          state.firstLoadDone = true;
          updateStats(null);
          renderGallery();
          setSyncStatus('live', 'Sẵn sàng • 0 ảnh');
          return;
        }
        if (refInfo.sha) {
          ref = refInfo.sha;
          state.currentRefSha = refInfo.sha;
        }
      } catch (apiErr) {
        // Rate limit or offline API fallback -> directly read raw branch manifest
        console.warn('GitHub API ref check fallback:', apiErr);
      }

      try {
        manifest = await fetchManifestByRef(ref);
      } catch {
        manifest = await fetchContentsFallback();
      }

      if (!manifest) {
        state.images = [];
        state.firstLoadDone = true;
        updateStats(null);
        renderGallery();
        setSyncStatus('live', 'Sẵn sàng • 0 ảnh');
        return;
      }

      const normalized = normalizeImages(manifest, ref);
      const newCount = state.firstLoadDone
        ? normalized.filter((img) => !state.knownIds.has(img.id)).length
        : 0;

      state.images = normalized;
      state.knownIds = new Set(normalized.map((img) => img.id));
      state.firstLoadDone = true;

      updateStats(manifest.updated_at);
      renderGallery();
      setSyncStatus('live', `Live • ${state.images.length} ảnh`);

      if (newCount > 0) {
        toast(`🔥 +${newCount} ảnh Hu Tao mới vừa đồng bộ lên Web!`);
      } else if (manual) {
        toast(`✨ Đã cập nhật mới nhất (${state.images.length} ảnh)`);
      }
    } catch (err) {
      console.error('Sync failed:', err);
      setSyncStatus('error', 'Lỗi kết nối GitHub');
      if (!state.firstLoadDone) {
        el.loadingState.classList.add('hidden');
        el.emptyState.classList.remove('hidden');
        el.emptyTitle.textContent = 'Không thể tải danh sách ảnh lúc này';
        el.emptyDesc.textContent =
          'Kiểm tra kết nối mạng hoặc thử bấm nút Làm mới. Nếu repo đang trống, hãy dùng App Dấu Chấm Trắng để lưu ảnh đầu tiên!';
      }
    } finally {
      state.isFetching = false;
      el.btnRefresh.classList.remove('spinning');
    }
  }

  function updateStats(updatedAt) {
    el.statCount.textContent = String(state.images.length);
    el.statFavs.textContent = String(
      state.images.filter((img) => state.favorites.has(img.id)).length
    );
    const totalBytes = state.images.reduce((sum, img) => sum + (img.size || 0), 0);
    el.statSize.textContent = formatBytes(totalBytes);
    el.statUpdated.textContent = updatedAt ? formatDate(updatedAt) : 'Chưa có';
  }

  function getOrientation(img) {
    if (!img.width || !img.height) return 'unknown';
    const ratio = img.width / img.height;
    if (ratio > 1.12) return 'landscape';
    if (ratio < 0.89) return 'portrait';
    return 'square';
  }

  function applyFiltersAndSort() {
    const q = state.search.trim().toLowerCase();
    let list = state.images.filter((img) => {
      if (state.filter === 'favorites' && !state.favorites.has(img.id)) return false;
      if (
        (state.filter === 'portrait' ||
          state.filter === 'landscape' ||
          state.filter === 'square') &&
        getOrientation(img) !== state.filter
      ) {
        return false;
      }
      if (q) {
        const hay = `${img.filename} ${img.added_at} ${img.width}x${img.height}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (state.sort === 'newest') {
      list.sort((a, b) => (b.added_at || '').localeCompare(a.added_at || ''));
    } else if (state.sort === 'oldest') {
      list.sort((a, b) => (a.added_at || '').localeCompare(b.added_at || ''));
    } else if (state.sort === 'resolution') {
      list.sort((a, b) => b.width * b.height - a.width * a.height);
    } else if (state.sort === 'size') {
      list.sort((a, b) => b.size - a.size);
    } else if (state.sort === 'random') {
      for (let i = list.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [list[i], list[j]] = [list[j], list[i]];
      }
    }

    state.filtered = list;
  }

  function renderGallery() {
    el.loadingState.classList.add('hidden');
    applyFiltersAndSort();

    el.gallery.className = `gallery layout-${state.layout}`;
    el.gallery.innerHTML = '';

    if (state.filtered.length === 0) {
      el.emptyState.classList.remove('hidden');
      if (state.images.length > 0) {
        el.emptyTitle.textContent = 'Không tìm thấy ảnh phù hợp';
        el.emptyDesc.textContent = 'Thử đổi bộ lọc hoặc xóa từ khóa tìm kiếm để xem toàn bộ bộ sưu tập.';
      } else {
        el.emptyTitle.textContent = 'Chưa có ảnh Hu Tao nào trong kho!';
        el.emptyDesc.innerHTML =
          'Mở ứng dụng <strong>HutaoDot</strong> trên máy tính, kéo <strong>dấu chấm trắng</strong> vào bất kỳ bức ảnh nào và bấm <strong>chuột phải</strong> — ảnh sẽ tự động lưu vào <code>D:\\PrivateApp\\Hutao\\HutaoImages</code> và xuất hiện ngay tại đây!';
      }
      return;
    }

    el.emptyState.classList.add('hidden');
    const frag = document.createDocumentFragment();

    state.filtered.forEach((img, idx) => {
      const card = document.createElement('article');
      card.className = 'card';
      card.tabIndex = 0;
      card.style.animationDelay = `${Math.min(idx * 25, 350)}ms`;

      const isFav = state.favorites.has(img.id);
      const ratioStyle =
        state.layout === 'masonry' && img.width && img.height
          ? `aspect-ratio: ${img.width} / ${img.height};`
          : '';

      const resText = img.width && img.height ? `${img.width}×${img.height}` : 'HD';
      const metaText = [formatBytes(img.size), img.added_at ? formatDate(img.added_at) : '']
        .filter(Boolean)
        .join(' • ');

      card.innerHTML = `
        <div class="card-media" style="${ratioStyle} background-color: ${escapeAttr(img.dominant_color)};">
          <img
            src="${escapeAttr(img.thumbUrl)}"
            alt="${escapeAttr(img.filename)}"
            loading="lazy"
            decoding="async"
          />
          ${isFav ? '<span class="card-fav-persistent" aria-hidden="true">♥</span>' : ''}
          <div class="card-overlay">
            <div class="card-top">
              <span class="res-badge">${escapeHtml(resText)}</span>
              <button class="card-fav-btn ${isFav ? 'is-fav' : ''}" title="Yêu thích" aria-label="Yêu thích">
                ${isFav ? '♥' : '♡'}
              </button>
            </div>
            <div class="card-bottom">
              <div class="card-info">
                <span class="card-name">${escapeHtml(img.filename)}</span>
                <span class="card-meta">${escapeHtml(metaText)}</span>
              </div>
              <div class="card-quick-actions">
                <button class="mini-action btn-copy-card" title="Sao chép link ảnh" aria-label="Sao chép link">🔗</button>
                <button class="mini-action btn-dl-card" title="Tải ảnh gốc" aria-label="Tải ảnh gốc">⬇</button>
              </div>
            </div>
          </div>
        </div>
      `;

      const imgEl = card.querySelector('img');
      imgEl.addEventListener('load', () => imgEl.classList.add('loaded'));
      imgEl.addEventListener('error', () => {
        if (imgEl.dataset.fallbackStage === '1') {
          imgEl.dataset.fallbackStage = '2';
          imgEl.src = img.fullUrl;
        } else if (!imgEl.dataset.fallbackStage) {
          imgEl.dataset.fallbackStage = '1';
          imgEl.src = img.thumbFallbackUrl;
        }
      });

      card.querySelector('.card-fav-btn').addEventListener('click', (e) => {
        e.stopPropagation();
        toggleFavorite(img.id);
        renderGallery();
      });

      card.querySelector('.btn-copy-card').addEventListener('click', (e) => {
        e.stopPropagation();
        copyLink(img.fullUrl);
      });

      card.querySelector('.btn-dl-card').addEventListener('click', (e) => {
        e.stopPropagation();
        downloadImage(img);
      });

      card.addEventListener('click', () => openLightbox(idx));
      card.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          openLightbox(idx);
        }
      });

      frag.appendChild(card);
    });

    el.gallery.appendChild(frag);
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function escapeAttr(str) {
    return escapeHtml(str).replace(/'/g, '&#39;');
  }

  function toggleFavorite(id) {
    if (state.favorites.has(id)) {
      state.favorites.delete(id);
    } else {
      state.favorites.add(id);
    }
    saveFavorites();
  }

  async function copyLink(url) {
    try {
      await navigator.clipboard.writeText(url);
      toast('🔗 Đã sao chép đường dẫn ảnh gốc!');
    } catch {
      toast('⚠️ Không thể truy cập clipboard.');
    }
  }

  async function downloadImage(img) {
    toast(`⬇ Đang tải ${img.filename}...`, 2200);
    try {
      const res = await fetch(img.fullUrl);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = objUrl;
      a.download = img.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
    } catch {
      window.open(img.fullUrl, '_blank', 'noopener,noreferrer');
    }
  }

  // Lightbox Logic
  function openLightbox(index) {
    if (!state.filtered.length) return;
    state.lbIndex = (index + state.filtered.length) % state.filtered.length;
    el.lightbox.classList.remove('hidden');
    document.body.style.overflow = 'hidden';
    showLightboxImage();
  }

  function closeLightbox() {
    stopSlideshow();
    el.lightbox.classList.add('hidden');
    document.body.style.overflow = '';
    state.lbIndex = -1;
  }

  function resetZoom() {
    state.zoom = 1;
    state.panX = 0;
    state.panY = 0;
    applyTransform();
  }

  function applyTransform() {
    el.lbImage.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`;
    el.lbZoomLabel.textContent = `${Math.round(state.zoom * 100)}%`;
  }

  function showLightboxImage() {
    const img = state.filtered[state.lbIndex];
    if (!img) return;
    resetZoom();

    el.lbSpinner.classList.remove('hidden');
    el.lbImage.style.opacity = '0.25';
    el.lbCounter.textContent = `${state.lbIndex + 1} / ${state.filtered.length}`;
    el.lbFilename.textContent = img.filename;

    const dims = img.width && img.height ? `${img.width} × ${img.height} px` : 'Độ phân giải gốc';
    el.lbDetails.textContent = `${dims} • ${formatBytes(img.size)} • ${formatDate(img.added_at)}`;

    if (img.source_url) {
      el.lbSourceLink.href = img.source_url;
      el.lbSourceLink.classList.remove('hidden');
    } else {
      el.lbSourceLink.classList.add('hidden');
    }

    updateLightboxFavButton();

    el.lbImage.onload = () => {
      el.lbSpinner.classList.add('hidden');
      el.lbImage.style.opacity = '1';
    };
    el.lbImage.onerror = () => {
      if (el.lbImage.src !== img.fullFallbackUrl) {
        el.lbImage.src = img.fullFallbackUrl;
      } else {
        el.lbSpinner.classList.add('hidden');
        el.lbImage.style.opacity = '1';
      }
    };
    el.lbImage.src = img.fullUrl;
  }

  function updateLightboxFavButton() {
    const img = state.filtered[state.lbIndex];
    if (!img) return;
    const fav = state.favorites.has(img.id);
    el.lbFav.textContent = fav ? '♥' : '♡';
    el.lbFav.classList.toggle('active', fav);
  }

  function stepLightbox(delta) {
    if (!state.filtered.length) return;
    state.lbIndex = (state.lbIndex + delta + state.filtered.length) % state.filtered.length;
    showLightboxImage();
  }

  function toggleSlideshow() {
    if (state.slideshowTimer) {
      stopSlideshow();
    } else {
      el.lbSlideshow.textContent = '⏸ Dừng chiếu';
      el.lbSlideshow.classList.add('active');
      state.slideshowTimer = setInterval(() => stepLightbox(1), 4000);
    }
  }

  function stopSlideshow() {
    if (state.slideshowTimer) {
      clearInterval(state.slideshowTimer);
      state.slideshowTimer = null;
    }
    el.lbSlideshow.textContent = '▶ Trình chiếu';
    el.lbSlideshow.classList.remove('active');
  }

  // Ambient Plum Blossom Particle Canvas
  function initBlossoms() {
    const canvas = el.blossomCanvas;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let width = (canvas.width = window.innerWidth);
    let height = (canvas.height = window.innerHeight);

    const petals = Array.from({ length: 24 }, () => makePetal(width, height, true));

    function makePetal(w, h, randomY) {
      const isGhostEmber = Math.random() < 0.22;
      return {
        x: Math.random() * w,
        y: randomY ? Math.random() * h : -20,
        size: isGhostEmber ? 3 + Math.random() * 3.5 : 5 + Math.random() * 6,
        vx: -0.4 - Math.random() * 0.7,
        vy: isGhostEmber ? -0.35 - Math.random() * 0.45 : 0.45 + Math.random() * 0.85,
        rot: Math.random() * Math.PI * 2,
        vrot: (Math.random() - 0.5) * 0.03,
        sway: Math.random() * Math.PI * 2,
        alpha: 0.25 + Math.random() * 0.48,
        ember: isGhostEmber,
      };
    }

    window.addEventListener('resize', () => {
      width = canvas.width = window.innerWidth;
      height = canvas.height = window.innerHeight;
    });

    function tick() {
      ctx.clearRect(0, 0, width, height);
      if (state.effectsEnabled && !document.hidden) {
        for (const p of petals) {
          p.sway += 0.02;
          p.x += p.vx + Math.sin(p.sway) * 0.45;
          p.y += p.vy;
          p.rot += p.vrot;

          if (p.ember && p.y < -20) {
            p.y = height + 20;
            p.x = Math.random() * width;
          } else if (!p.ember && (p.y > height + 24 || p.x < -30)) {
            p.y = -20;
            p.x = Math.random() * (width + 120);
          }

          ctx.save();
          ctx.translate(p.x, p.y);
          ctx.rotate(p.rot);
          ctx.globalAlpha = p.alpha;

          if (p.ember) {
            const grad = ctx.createRadialGradient(0, 0, 0, 0, 0, p.size * 2.2);
            grad.addColorStop(0, '#fbbf24');
            grad.addColorStop(0.5, '#ef4444');
            grad.addColorStop(1, 'transparent');
            ctx.fillStyle = grad;
            ctx.beginPath();
            ctx.arc(0, 0, p.size * 2.2, 0, Math.PI * 2);
            ctx.fill();
          } else {
            ctx.fillStyle = '#ef4444';
            ctx.beginPath();
            ctx.moveTo(0, -p.size);
            ctx.bezierCurveTo(p.size, -p.size * 0.5, p.size * 0.9, p.size * 0.8, 0, p.size);
            ctx.bezierCurveTo(-p.size * 0.9, p.size * 0.8, -p.size, -p.size * 0.5, 0, -p.size);
            ctx.fill();
          }

          ctx.restore();
        }
      }
      requestAnimationFrame(tick);
    }

    requestAnimationFrame(tick);
  }

  // Event Bindings
  function bindEvents() {
    el.btnRefresh.addEventListener('click', () => syncGallery({ manual: true }));

    el.btnRandom.addEventListener('click', () => {
      if (!state.filtered.length) {
        toast('Chưa có ảnh nào để chọn ngẫu nhiên!');
        return;
      }
      const randIdx = Math.floor(Math.random() * state.filtered.length);
      openLightbox(randIdx);
    });

    el.btnEffects.addEventListener('click', () => {
      state.effectsEnabled = !state.effectsEnabled;
      el.btnEffects.classList.toggle('active', state.effectsEnabled);
      el.blossomCanvas.classList.toggle('paused', !state.effectsEnabled);
    });

    el.btnGuide.addEventListener('click', () => el.guideModal.classList.remove('hidden'));

    el.btnSettings.addEventListener('click', () => {
      el.cfgRepo.value = state.config.repo;
      el.cfgBranch.value = state.config.branch;
      el.cfgToken.value = state.config.token || '';
      el.settingsModal.classList.remove('hidden');
    });

    document.querySelectorAll('[data-close-modal]').forEach((node) => {
      node.addEventListener('click', () => {
        const target = document.getElementById(node.dataset.closeModal);
        if (target) target.classList.add('hidden');
      });
    });

    el.cfgSave.addEventListener('click', () => {
      saveConfig({
        repo: el.cfgRepo.value.trim() || DEFAULT_CONFIG.repo,
        branch: el.cfgBranch.value.trim() || DEFAULT_CONFIG.branch,
        token: el.cfgToken.value.trim(),
      });
      state.refEtag = null;
      state.firstLoadDone = false;
      el.settingsModal.classList.add('hidden');
      toast('⚙️ Đã lưu cấu hình, đang tải lại...');
      syncGallery({ manual: true });
    });

    el.cfgReset.addEventListener('click', () => {
      saveConfig(DEFAULT_CONFIG);
      el.cfgRepo.value = DEFAULT_CONFIG.repo;
      el.cfgBranch.value = DEFAULT_CONFIG.branch;
      el.cfgToken.value = '';
      state.refEtag = null;
      toast('Đã khôi phục cấu hình mặc định');
    });

    el.searchInput.addEventListener('input', () => {
      state.search = el.searchInput.value;
      renderGallery();
    });

    el.sortSelect.addEventListener('change', () => {
      state.sort = el.sortSelect.value;
      renderGallery();
    });

    el.filterPills.forEach((pill) => {
      pill.addEventListener('click', () => {
        el.filterPills.forEach((p) => {
          p.classList.remove('active');
          p.setAttribute('aria-selected', 'false');
        });
        pill.classList.add('active');
        pill.setAttribute('aria-selected', 'true');
        state.filter = pill.dataset.filter;
        renderGallery();
      });
    });

    el.layoutBtns.forEach((btn) => {
      btn.addEventListener('click', () => {
        el.layoutBtns.forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        state.layout = btn.dataset.layout;
        renderGallery();
      });
    });

    // Lightbox events
    el.lbClose.addEventListener('click', closeLightbox);
    el.lbBackdrop.addEventListener('click', closeLightbox);
    el.lbPrev.addEventListener('click', () => stepLightbox(-1));
    el.lbNext.addEventListener('click', () => stepLightbox(1));
    el.lbSlideshow.addEventListener('click', toggleSlideshow);

    el.lbZoomIn.addEventListener('click', () => {
      state.zoom = Math.min(4, +(state.zoom + 0.35).toFixed(2));
      applyTransform();
    });
    el.lbZoomOut.addEventListener('click', () => {
      state.zoom = Math.max(0.5, +(state.zoom - 0.35).toFixed(2));
      if (state.zoom <= 1) {
        state.panX = 0;
        state.panY = 0;
      }
      applyTransform();
    });
    el.lbZoomReset.addEventListener('click', resetZoom);

    el.lbStage.addEventListener(
      'wheel',
      (e) => {
        e.preventDefault();
        const delta = e.deltaY < 0 ? 0.2 : -0.2;
        state.zoom = Math.min(4, Math.max(0.5, +(state.zoom + delta).toFixed(2)));
        if (state.zoom <= 1) {
          state.panX = 0;
          state.panY = 0;
        }
        applyTransform();
      },
      { passive: false }
    );

    el.lbImage.addEventListener('dblclick', () => {
      if (state.zoom > 1) {
        resetZoom();
      } else {
        state.zoom = 2.2;
        applyTransform();
      }
    });

    el.lbImage.addEventListener('mousedown', (e) => {
      if (state.zoom <= 1) return;
      state.isDragging = true;
      state.dragStartX = e.clientX - state.panX;
      state.dragStartY = e.clientY - state.panY;
      el.lbImage.classList.add('dragging');
    });

    window.addEventListener('mousemove', (e) => {
      if (!state.isDragging) return;
      state.panX = e.clientX - state.dragStartX;
      state.panY = e.clientY - state.dragStartY;
      applyTransform();
    });

    window.addEventListener('mouseup', () => {
      if (!state.isDragging) return;
      state.isDragging = false;
      el.lbImage.classList.remove('dragging');
    });

    el.lbFav.addEventListener('click', () => {
      const img = state.filtered[state.lbIndex];
      if (!img) return;
      toggleFavorite(img.id);
      updateLightboxFavButton();
      renderGallery();
    });

    el.lbCopy.addEventListener('click', () => {
      const img = state.filtered[state.lbIndex];
      if (img) copyLink(img.fullUrl);
    });

    el.lbDownload.addEventListener('click', () => {
      const img = state.filtered[state.lbIndex];
      if (img) downloadImage(img);
    });

    window.addEventListener('keydown', (e) => {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;

      if (!el.lightbox.classList.contains('hidden')) {
        if (e.key === 'Escape') closeLightbox();
        else if (e.key === 'ArrowLeft') stepLightbox(-1);
        else if (e.key === 'ArrowRight') stepLightbox(1);
        else if (e.key === ' ') {
          e.preventDefault();
          toggleSlideshow();
        } else if (e.key === '+' || e.key === '=') {
          state.zoom = Math.min(4, +(state.zoom + 0.35).toFixed(2));
          applyTransform();
        } else if (e.key === '-') {
          state.zoom = Math.max(0.5, +(state.zoom - 0.35).toFixed(2));
          applyTransform();
        } else if (e.key === '0') {
          resetZoom();
        } else if (e.key.toLowerCase() === 'f') {
          el.lbFav.click();
        } else if (e.key.toLowerCase() === 'd') {
          el.lbDownload.click();
        }
        return;
      }

      if (e.key === 'Escape') {
        el.guideModal.classList.add('hidden');
        el.settingsModal.classList.add('hidden');
      } else if (e.key.toLowerCase() === 'r' && !e.ctrlKey && !e.metaKey) {
        syncGallery({ manual: true });
      }
    });

    // Auto-poll while tab is active
    setInterval(() => {
      if (!document.hidden) {
        syncGallery({ manual: false });
      }
    }, POLL_INTERVAL_MS);

    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) {
        syncGallery({ manual: false });
      }
    });
  }

  // Boot
  el.heroQuote.textContent = QUOTES[Math.floor(Math.random() * QUOTES.length)];
  bindEvents();
  initBlossoms();
  syncGallery({ manual: false });
})();
