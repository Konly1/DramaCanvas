"use strict";

(() => {
  const $ = (id) => document.getElementById(id);

  const state = {
    token: null,
    session: null,
    sessionPromise: null,
    activeEpisode: null,
    episodes: [],
    episodeBusy: false,
    importBusy: false,
    importPreview: null,
    importFile: null,
    importPreviewSeq: 0,
    scriptLoadSeq: 0,
    scriptSaveSeq: 0,
    scriptSaveChain: Promise.resolve(),
    scriptTimer: null,
    scriptDirty: false,
    scriptPreviewMode: "edit",
    shots: [],
    assets: [],
    inbox: [],
    delivery: null,
    activeShotId: null,
    activeShot: null,
    previewTakeId: null,
    selectedAssetId: null,
    publicAssets: [],
    publicAssetCategory: "character",
    publicAssetLoadSeq: 0,
    publicAssetLoadBusy: false,
    publicAssetBusy: false,
    publicAssetDirty: new Set(),
    publicAssetSaveTimers: new Map(),
    publicAssetSaveSeq: new Map(),
    publicAssetPending: new Map(),
    publicAssetSaveChain: Promise.resolve(),
    attachAssetId: null,
    compareTakeId: null,
    draftRefs: [],
    seam: null,
    shotPage: 0,
    versionPage: 0,
    refPage: 0,
    storyboardDrafts: new Map(),
    trackedBusy: false,
    archiveBusy: false,
    archiveSeq: 0,
    archiveTarget: null,
    archiveInventory: [],
    archiveInbox: [],
    davinciBusy: false,
  };

  const WORKSPACES = ["script", "image", "video", "delivery"];
  const IMPORT_FILE_MAX_BYTES = 700 * 1024;
  const IMPORT_FILE_SUFFIXES = new Set([
    ".xlsx", ".csv", ".tsv", ".txt", ".md",
  ]);
  const SCRIPT_FILE_SUFFIXES = new Set([".txt", ".md"]);
  const episodeScriptSaveDelay = 600;
  const publicAssetSaveDelay = 600;
  const ARCHIVE_IMAGE_SUFFIXES = new Set([
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff",
  ]);
  const ARCHIVE_VIDEO_SUFFIXES = new Set([
    ".mp4", ".webm", ".mov", ".m4v", ".mkv",
  ]);
  const SHOT_SIZE_CHOICES = [
    "空", "大远景", "远景", "全景", "中景", "近景", "特写", "大特写",
  ];
  const CAMERA_MOVE_CHOICES = [
    "空", "固定", "推", "拉", "摇", "移", "跟", "升降", "手持", "其他",
  ];

  const els = {
    projectName: $("project-name"),
    sessionStatus: $("session-status"),
    episodeSelect: $("episode-select"),
    newEpisode: $("new-episode"),
    newEpisodeDialog: $("new-episode-dialog"),
    newEpisodeForm: $("new-episode-form"),
    newEpisodeId: $("new-episode-id"),
    newEpisodeError: $("new-episode-error"),
    newEpisodeSubmit: $("new-episode-submit"),
    libraryPath: $("library-path"),
    openStoryboardImport: $("open-storyboard-import"),
    storyboardImportDialog: $("storyboard-import-dialog"),
    storyboardImportText: $("storyboard-import-text"),
    storyboardImportPreview: $("storyboard-import-preview"),
    storyboardImportConfirm: $("storyboard-import-confirm"),
    storyboardImportReport: $("storyboard-import-report"),
    storyboardImportEpisode: $("storyboard-import-episode"),
    storyboardImportFile: $("storyboard-import-file"),
    toggleEpisodeScript: $("toggle-episode-script"),
    episodeScriptPanel: $("episode-script-panel"),
    episodeScriptText: $("episode-script-text"),
    episodeScriptFile: $("episode-script-file"),
    episodeScriptStatus: $("episode-script-status"),
    episodeScriptPreview: $("episode-script-preview"),
    episodeScriptPreviewToggle: $("episode-script-preview-toggle"),
    episodeScriptEditToggle: $("episode-script-edit-toggle"),
    togglePublicAssets: $("toggle-public-assets"),
    publicAssetsPanel: $("public-assets-panel"),
    publicAssetsStatus: $("public-assets-status"),
    publicAssetFilter: $("public-asset-filter"),
    publicAssetList: $("public-asset-list"),
    publicAssetEmpty: $("public-asset-empty"),
    extractPublicAssets: $("extract-public-assets"),
    newPublicAsset: $("new-public-asset"),
    publicAssetForm: $("public-asset-form"),
    publicAssetCategory: $("public-asset-category"),
    publicAssetName: $("public-asset-name"),
    publicAssetCreate: $("public-asset-create"),
    publicAssetCancel: $("public-asset-cancel"),
    exportStoryboardCsv: $("export-storyboard-csv"),
    printStoryboard: $("print-storyboard"),
    storyboardPrintView: $("storyboard-print-view"),
    storyboardPrintBody: $("storyboard-print-body"),
    storyboardPrintMeta: $("storyboard-print-meta"),
    printStoryboardRun: $("print-storyboard-run"),
    closeStoryboardPrint: $("close-storyboard-print"),
    shortcutsDialog: $("shortcuts-dialog"),
    closeShortcuts: $("close-shortcuts"),
    workspaceShot: $("workspace-shot"),
    scriptShotLabel: $("script-shot-label"),
    scriptState: $("script-state"),
    storyboardBody: $("storyboard-body"),
    storyboardEmpty: $("storyboard-empty"),
    storyboardTotal: $("storyboard-total"),
    storyboardTable: $("storyboard-table"),
    storyboardFilter: $("storyboard-filter"),
    storyboardStatusFilter: $("storyboard-status-filter"),
    storyboardColumnsToggle: $("storyboard-columns-toggle"),
    storyboardColumnChoices: $("storyboard-column-choices"),
    imageShotLabel: $("image-shot-label"),
    imageShotDescription: $("image-shot-description"),
    imageState: $("image-state"),
    imageActualNote: $("image-actual-note"),
    imageActualState: $("image-actual-state"),
    imageActualRefs: $("image-actual-refs"),
    imageForkBtn: $("image-fork-btn"),
    videoAttach: $("video-attach"),
    projectCreateForm: $("project-create-form"),
    projectCreateName: $("project-create-name"),
    projectCreateState: $("project-create-state"),
    projectCreateHint: $("project-create-hint"),
    notice: $("notice"),
    shotCount: $("shot-count"),
    shotList: $("shot-list"),
    shotEmpty: $("shot-empty"),
    shotCreateForm: $("shot-create-form"),
    shotCreateTitle: $("shot-create-title"),
    shotInsertHint: $("shot-insert-hint"),
    inboxCount: $("inbox-count"),
    inboxList: $("inbox-list"),
    inboxEmpty: $("inbox-empty"),
    refreshInbox: $("refresh-inbox"),
    openImageArchive: $("open-image-archive"),
    openVideoArchive: $("open-video-archive"),
    archiveDialog: $("archive-dialog"),
    archiveClose: $("archive-close"),
    archiveContext: $("archive-context"),
    archiveFiles: $("archive-files"),
    archiveDropzone: $("archive-dropzone"),
    archiveSourceTags: $("archive-source-tags"),
    archiveSource: $("archive-source"),
    archiveWarning: $("archive-warning"),
    archiveStatus: $("archive-status"),
    archiveCount: $("archive-count"),
    refreshArchive: $("refresh-archive"),
    archiveList: $("archive-list"),
    archiveEmpty: $("archive-empty"),
    archiveInboxCount: $("archive-inbox-count"),
    archiveInboxList: $("archive-inbox-list"),
    archiveInboxEmpty: $("archive-inbox-empty"),
    exportDavinci: $("export-davinci"),
    davinciExportReport: $("davinci-export-report"),
    deliveryState: $("delivery-state"),
    deliverySummary: $("delivery-summary"),
    deliveryList: $("delivery-list"),
    deliveryNote: $("delivery-note"),
    snapshotDelivery: $("snapshot-delivery"),
    activeKicker: $("active-shot-kicker"),
    activeTitle: $("active-shot-title"),
    shotDescription: $("shot-description"),
    saveShotDescription: $("save-shot-description"),
    deleteShot: $("delete-shot"),
    takeBadge: $("take-badge"),
    takeVideo: $("take-video"),
    playerEmpty: $("player-empty"),
    previewLabel: $("preview-label"),
    activeMeta: $("active-shot-meta"),
    previewBtn: $("preview-btn"),
    selectTake: $("select-take"),
    reviewKeep: $("review-keep"),
    reviewRedo: $("review-redo"),
    compareToggle: $("compare-toggle"),
    comparePanel: $("compare-panel"),
    compareSelect: $("compare-select"),
    compareA: $("compare-a"),
    compareB: $("compare-b"),
    compareALabel: $("compare-a-label"),
    compareBLabel: $("compare-b-label"),
    compareAEmpty: $("compare-a-empty"),
    compareBEmpty: $("compare-b-empty"),
    compareClose: $("compare-close"),
    seamStatus: $("seam-status"),
    seamDirection: $("seam-direction"),
    seamLoad: $("seam-load"),
    seamHint: $("seam-hint"),
    seamBody: $("seam-body"),
    seamLeftImage: $("seam-left-image"),
    seamRightImage: $("seam-right-image"),
    seamLeftLabel: $("seam-left-label"),
    seamRightLabel: $("seam-right-label"),
    seamOrder: $("seam-order"),
    seamBinding: $("seam-binding"),
    seamConfirm: $("seam-confirm"),
    seamBind: $("seam-bind"),
    versionHint: $("version-hint"),
    versionStrip: $("version-strip"),
    versionEmpty: $("version-empty"),
    draftEmpty: $("draft-empty"),
    draftFields: $("draft-fields"),
    draftPrompt: $("draft-prompt"),
    draftModel: $("draft-model"),
    draftDuration: $("draft-duration"),
    draftBatch: $("draft-batch"),
    draftRefCount: $("draft-ref-count"),
    draftRefs: $("draft-refs"),
    draftRefEmpty: $("draft-ref-empty"),
    forkBtn: $("fork-btn"),
    saveDraft: $("save-draft"),
    copyShotDraft: $("copy-shot-draft"),
    copyEditorDraft: $("copy-editor-draft"),
    openAssetDialog: $("open-asset-dialog"),
    generateText: $("generate-text"),
    copyText: $("copy-text"),
    requestText: $("request-text"),
    contextToken: $("context-token"),
    contextList: $("context-list"),
    refCount: $("ref-count"),
    referenceList: $("reference-list"),
    refEmpty: $("ref-empty"),
    referencePreviewDialog: $("reference-preview-dialog"),
    referencePreviewImage: $("reference-preview-image"),
    referencePreviewViewport: $("reference-preview-viewport"),
    referencePreviewRole: $("reference-preview-role"),
    referencePreviewPath: $("reference-preview-path"),
    referencePreviewZoom: $("reference-preview-zoom"),
    assetList: $("asset-list"),
    assetEmpty: $("asset-empty"),
    refreshAssets: $("refresh-assets"),
    assetRegisterForm: $("asset-register-form"),
    assetRegisterPath: $("asset-register-path"),
    selectedAsset: $("selected-asset"),
    promptEditor: $("prompt-editor"),
    promptState: $("prompt-state"),
    addRef: $("add-ref"),
    savePrompt: $("save-prompt"),
    assetDialog: $("asset-dialog"),
    videoAssetList: $("video-asset-list"),
    assetDialogNote: $("asset-dialog-note"),
    confirmReferences: $("confirm-references"),
    confirmAttach: $("confirm-attach"),
    cancelAttach: $("cancel-attach"),
  };

  let noticeTimer = null;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clear(node) {
    node.replaceChildren();
  }

  function pad(value) {
    const number = Number(value);
    return Number.isFinite(number) ? String(number).padStart(3, "0") : "—";
  }

  function shotNumber(shot) {
    if (!shot) return "—";
    if (shot.shot_number) return String(shot.shot_number);
    return pad(shot.order);
  }

  function statusLabel(status) {
    if (status === "attached") return "已附加";
    if (status === "draft") return "草稿";
    return status ? String(status) : "未知";
  }

  function decisionLabel(decision) {
    if (decision === "keep") return "保留";
    if (decision === "redo") return "重做";
    if (decision === "reject") return "退回";
    return decision ? String(decision) : "未审阅";
  }

  function formatSize(size) {
    const bytes = Number(size);
    if (!Number.isFinite(bytes) || bytes < 0) return "—";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function mediaUrl(assetId) {
    return `/media/${encodeURIComponent(String(assetId))}`;
  }

  function baseName(relativePath) {
    const parts = String(relativePath || "").split("/");
    return parts[parts.length - 1] || "未命名素材";
  }

  function findTake(shot, takeId) {
    if (!shot) return null;
    return shot.takes.find((take) => take.id === takeId) || null;
  }

  function currentTake() {
    return findTake(state.activeShot, state.previewTakeId);
  }

  function findAsset(assetId) {
    const found = state.assets.find(
      (asset) => asset.asset_id === assetId || asset.id === assetId
    );
    if (found) return found;
    const inboxItem = state.inbox.find(
      (item) => item.asset_id === assetId || item.id === assetId
    );
    return inboxItem || null;
  }

  function assetPath(assetId) {
    const asset = findAsset(assetId);
    if (asset && asset.relative_path) return asset.relative_path;
    const take = currentTake();
    const ref = take && take.references.find((item) => item.asset_id === assetId);
    return (ref && ref.relative_path) || "未登记素材";
  }

  function setNotice(message, kind = "ok") {
    if (!els.notice) return;
    window.clearTimeout(noticeTimer);
    els.notice.textContent = message;
    els.notice.dataset.kind = kind;
    els.notice.hidden = false;
    noticeTimer = window.setTimeout(() => {
      els.notice.hidden = true;
    }, 5200);
  }

  function fail(error) {
    const message = error instanceof Error ? error.message : String(error);
    setNotice(message || "操作失败", "error");
  }

  function run(task) {
    Promise.resolve()
      .then(task)
      .catch(fail);
  }

  const historyLimit = 20;
  const history = { undo: [], redo: [] };
  let historyProject = null;
  let storyboardProject = null;
  let publicAssetsProject = null;
  let imageWorkspace = null;
  let imageIntendedMode = "";

  function resetHistory() {
    history.undo.length = 0;
    history.redo.length = 0;
  }

  function rememberHistory(entry) {
    history.undo.push(entry);
    if (history.undo.length > historyLimit) {
      history.undo.splice(0, history.undo.length - historyLimit);
    }
    history.redo.length = 0;
  }

  function storyboardTitleText(shot) {
    const title = shot && shot.title ? String(shot.title).trim() : "";
    if (!title || title === "未命名镜头") return "";
    if (title === `镜头 ${shotNumber(shot)}`) return "";
    return title;
  }

  function shotLabel(shot) {
    if (!shot) return "—";
    const title = storyboardTitleText(shot);
    return title ? `${shotNumber(shot)} · ${title}` : shotNumber(shot);
  }

  function syncTrackedControls() {
    const hasShot = Boolean(state.activeShot);
    const busy = state.trackedBusy;
    els.shotDescription.disabled = !hasShot;
    els.saveShotDescription.disabled = !hasShot || busy;
    els.deleteShot.disabled = !hasShot || busy;
  }

  function isEditableTarget(target) {
    if (!(target instanceof Element)) return false;
    if (target.isContentEditable) return true;
    return Boolean(
      target.closest("input, textarea, select, [contenteditable]")
    );
  }

  function hasOpenModal() {
    return Boolean(document.querySelector("dialog[open]"));
  }

  function neighborShotId(shotId) {
    const index = state.shots.findIndex((shot) => shot.id === shotId);
    if (index < 0) return null;
    for (let cursor = index + 1; cursor < state.shots.length; cursor += 1) {
      if (state.shots[cursor].id !== shotId) return state.shots[cursor].id;
    }
    for (let cursor = index - 1; cursor >= 0; cursor -= 1) {
      if (state.shots[cursor].id !== shotId) return state.shots[cursor].id;
    }
    return null;
  }

  function renderShotDescription(shot) {
    const shotId = shot ? shot.id : "";
    if (els.shotDescription.dataset.shotId !== shotId) {
      const value =
        shot && typeof shot.description === "string" ? shot.description : "";
      els.shotDescription.dataset.shotId = shotId;
      if (els.shotDescription.value !== value) {
        els.shotDescription.value = value;
      }
    }
    syncTrackedControls();
  }

  function setDescriptionField(value) {
    const text = typeof value === "string" ? value : "";
    if (els.shotDescription.value !== text) {
      els.shotDescription.value = text;
    }
  }

  function setSessionUi(kind, text) {
    els.sessionStatus.dataset.state = kind;
    els.sessionStatus.textContent = text;
  }

  function activeWorkspace() {
    const value = document.body.dataset.workspace || "script";
    return WORKSPACES.includes(value) ? value : "script";
  }

  function syncWorkspaceNav(workspace) {
    document.querySelectorAll("[data-workspace-target]").forEach((button) => {
      if (button.dataset.workspaceTarget === workspace) {
        button.setAttribute("aria-current", "page");
      } else {
        button.removeAttribute("aria-current");
      }
    });
  }

  function updateScriptState(shot) {
    if (!els.scriptState) return;
    if (!shot) {
      els.scriptState.textContent = "未选择";
      return;
    }
    const saved = typeof shot.description === "string" ? shot.description : "";
    const current = els.shotDescription ? els.shotDescription.value : saved;
    els.scriptState.textContent =
      current === saved ? "已保存" : "含未保存修改";
  }

  function renderActualReferences(take) {
    if (!els.imageActualRefs) return;
    clear(els.imageActualRefs);
    const references = take && Array.isArray(take.references) ? take.references : [];
    if (references.length === 0) {
      els.imageActualRefs.append(el("li", "hint", "该已附加版本没有参考图。"));
      return;
    }
    references.forEach((reference, index) => {
      const row = el("li", "actual-ref");
      row.append(
        el("span", "actual-ref-index", pad(index + 1)),
        el("span", "actual-ref-role", reference.role || "参考"),
        el("span", "actual-ref-path", reference.relative_path || "未登记素材")
      );
      els.imageActualRefs.append(row);
    });
  }

  function renderWorkspaceContext() {
    const shot = state.activeShot;
    const take = currentTake();
    const title = storyboardTitleText(shot);
    const shotLine = shot
      ? `镜头 ${shotNumber(shot)}${title ? ` · ${title}` : ""}`
      : "未选择镜头。";

    if (els.workspaceShot) {
      els.workspaceShot.textContent = shot
        ? `当前镜头 · ${shotNumber(shot)}${title ? ` · ${title}` : ""}`
        : "当前镜头 · 未选择";
    }
    if (els.scriptShotLabel) els.scriptShotLabel.textContent = shotLine;
    if (els.imageShotLabel) els.imageShotLabel.textContent = shotLine;

    const description = shot && els.shotDescription ? els.shotDescription.value : "";
    if (els.imageShotDescription) {
      els.imageShotDescription.textContent = description.trim()
        ? description
        : shot
          ? "该镜头还没有分镜描述。"
          : "选择镜头后显示分镜描述。";
      els.imageShotDescription.dataset.empty = String(!description.trim());
    }
    updateScriptState(shot);

    if (els.imageState) {
      if (!shot) {
        els.imageState.textContent = "未选择";
      } else if (!take) {
        els.imageState.textContent = "无版本";
      } else if (take.status === "draft") {
        els.imageState.textContent = `草稿 V${take.version}`;
      } else {
        els.imageState.textContent = `V${take.version} · ${statusLabel(take.status)}`;
      }
    }

    const actual = Boolean(take && take.status !== "draft");
    if (els.imageActualNote) els.imageActualNote.hidden = !actual;
    if (els.imageForkBtn) els.imageForkBtn.disabled = !actual;
    if (actual) {
      els.imageActualState.textContent =
        `V${take.version} · ${statusLabel(take.status)}`;
      renderActualReferences(take);
    } else if (els.imageActualRefs) {
      clear(els.imageActualRefs);
    }
  }

  function setWorkspace(name) {
    const workspace = WORKSPACES.includes(name) ? name : "script";
    const previous = document.body.dataset.workspace;
    if (previous === "image" && workspace !== "image" && imageWorkspace) {
      run(() => imageWorkspace.flush());
    }
    document.body.dataset.workspace = workspace;
    document.querySelectorAll("[data-workspace-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.workspacePanel !== workspace;
    });
    syncWorkspaceNav(workspace);
    if (workspace !== "video") {
      if (els.takeVideo && !els.takeVideo.paused) els.takeVideo.pause();
      for (const video of [els.compareA, els.compareB]) {
        if (video && !video.paused) video.pause();
      }
    }
    if (workspace === "image") {
      ensureImageWorkspace();
      run(() => imageWorkspace.open());
    }
    renderWorkspaceContext();
    if (workspace === "script") run(refreshStoryboardThumbnails);
    if (workspace === "delivery") run(renderDelivery);
  }

  async function api(path, options = {}) {
    const method = options.method || "GET";
    const headers = { Accept: "application/json" };
    let body;
    if (method !== "GET" && method !== "HEAD") {
      await ensureSession();
      headers["X-Canvas-Token"] = state.token;
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(options.body || {});
    }
    const response = await fetch(path, {
      method,
      headers,
      body,
      credentials: "same-origin",
    });
    const raw = await response.text();
    let data = null;
    if (raw) {
      try {
        data = JSON.parse(raw);
      } catch (error) {
        data = null;
      }
    }
    if (!response.ok) {
      const message =
        data && data.error
          ? data.error
          : `请求失败（HTTP ${response.status}）`;
      const error = new Error(message);
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  }

  function applySession(data) {
    const projectKey = data.project || "";
    const projectChanged =
      publicAssetsProject !== null && projectKey !== publicAssetsProject;
    if (projectChanged && imageWorkspace) {
      run(() => imageWorkspace.flush());
    }
    if (historyProject !== null && projectKey !== historyProject) {
      resetHistory();
    }
    if (storyboardProject !== null && projectKey !== storyboardProject) {
      state.storyboardDrafts.clear();
    }
    if (publicAssetsProject !== null && projectKey !== publicAssetsProject) {
      resetPublicAssetView();
    }
    historyProject = projectKey;
    storyboardProject = projectKey;
    publicAssetsProject = projectKey;
    state.session = data;
    state.token = data.token;
    if (data.active_episode) state.activeEpisode = data.active_episode;
    els.projectName.textContent = data.project
      ? `项目 · ${data.project}`
      : "本地项目";
    if (els.libraryPath) {
      const library = data.library_path || "";
      els.libraryPath.textContent = library
        ? `项目库 · ${library}`
        : "项目库 · 未配置";
      els.libraryPath.title = library;
    }
    setSessionUi("ready", "同源会话 · 就绪");
    els.contextToken.textContent = "同源令牌 · 已载入";
    syncEpisodeControls();
  }

  function episodeIds() {
    return state.episodes
      .map((episode) =>
        typeof episode === "string" ? episode : episode && episode.id
      )
      .filter(Boolean);
  }

  function renderEpisodeSelect() {
    if (!els.episodeSelect) return;
    clear(els.episodeSelect);
    const ids = episodeIds();
    if (state.activeEpisode && !ids.includes(state.activeEpisode)) {
      ids.push(state.activeEpisode);
    }
    for (const id of ids) {
      const option = el("option", "", id);
      option.value = id;
      els.episodeSelect.append(option);
    }
    if (state.activeEpisode) els.episodeSelect.value = state.activeEpisode;
    syncEpisodeControls();
  }

  function syncEpisodeControls() {
    const busy = state.episodeBusy || state.importBusy;
    if (els.episodeSelect) {
      els.episodeSelect.disabled = busy || state.episodes.length === 0;
    }
    if (els.newEpisode) els.newEpisode.disabled = busy;
    if (els.newEpisodeSubmit) els.newEpisodeSubmit.disabled = busy;
    if (els.openStoryboardImport) els.openStoryboardImport.disabled = busy;
    syncImportControls();
  }

  function importPreviewMatchesCurrent(preview) {
    if (!preview || !preview.ok) return false;
    if (preview.episode !== state.activeEpisode) return false;
    if (preview.project !== currentProjectKey()) return false;
    if (preview.filename) {
      return Boolean(
        state.importFile &&
          !els.storyboardImportText.value.trim() &&
          preview.filename === state.importFile.filename &&
          preview.file_base64 === state.importFile.file_base64
      );
    }
    return Boolean(
      !state.importFile &&
        preview.text === els.storyboardImportText.value
    );
  }

  function captureImportPreviewPayload() {
    const episode = state.activeEpisode || "";
    const file = state.importFile;
    const payload = { project: currentProjectKey(), episode };
    if (file) {
      payload.filename = file.filename;
      payload.file_base64 = file.file_base64;
    } else {
      payload.text = els.storyboardImportText
        ? els.storyboardImportText.value
        : "";
    }
    return payload;
  }

  function syncImportControls() {
    if (!els.storyboardImportPreview) return;
    const busy = state.episodeBusy || state.importBusy;
    const preview = state.importPreview;
    const exact = importPreviewMatchesCurrent(preview);
    els.storyboardImportPreview.disabled = busy;
    els.storyboardImportConfirm.disabled = busy || !exact;
    if (els.storyboardImportText) {
      els.storyboardImportText.disabled = state.importBusy;
    }
    if (els.storyboardImportFile) {
      els.storyboardImportFile.disabled = busy;
    }
    if (els.storyboardImportEpisode) {
      els.storyboardImportEpisode.textContent = state.activeEpisode
        ? `当前分集 · ${state.activeEpisode}`
        : "当前分集 · 未载入";
    }
  }

  function currentProjectKey() {
    return state.session && state.session.project
      ? String(state.session.project)
      : "";
  }

  function imageWorkspaceApi(path, options = {}) {
    const target = String(path || "");
    if (!target.startsWith("/") || target.startsWith("//")) {
      throw new Error("生图工作区只允许同源请求");
    }
    return api(target, options);
  }

  function ensureImageWorkspace() {
    if (imageWorkspace) return imageWorkspace;
    if (
      !window.DramaCanvasImageWorkspace ||
      typeof window.DramaCanvasImageWorkspace.create !== "function"
    ) {
      throw new Error("生图工作区脚本未载入");
    }
    imageWorkspace = window.DramaCanvasImageWorkspace.create({
      contextKey: currentProjectKey,
      api: imageWorkspaceApi,
      ensureSession,
      getToken: () => state.token || "",
      notice: setNotice,
      copyText: copyPlainText,
      run,
      invalidatePublicAssets: invalidatePublicAssetsSidebar,
      shotContext: () => ({
        shots: state.shots,
        shot: state.activeShot,
        episode: state.activeEpisode || "",
      }),
      selectShot: (shotId) => selectShot(shotId),
      saveStoryboardFields: patchStoryboardFields,
      storyboardChoices: {
        shotSize: SHOT_SIZE_CHOICES,
        cameraMove: CAMERA_MOVE_CHOICES,
      },
      refreshShot: () => loadShots(),
      insertShot: (shotId, options) => insertStoryboardShot(shotId, options),
      deleteShot: (shotId) => deleteStoryboardShot(shotId, { confirmed: true }),
      intendedMode: () => {
        const mode = imageIntendedMode;
        imageIntendedMode = "";
        return mode;
      },
    });
    imageWorkspace.mount();
    return imageWorkspace;
  }

  function flushImageWorkspace() {
    return imageWorkspace ? imageWorkspace.flush() : Promise.resolve();
  }

  function refreshImageWorkspaceEpisode() {
    if (!imageWorkspace || activeWorkspace() !== "image") {
      return Promise.resolve();
    }
    return imageWorkspace.refreshEpisode();
  }

  function invalidatePublicAssetsSidebar(assetId, description) {
    if (assetId && typeof description === "string") {
      const asset = publicAssetById(assetId);
      if (asset) asset.description = description;
    }
    if (els.publicAssetsPanel && !els.publicAssetsPanel.hidden) {
      run(async () => {
        await flushPublicAssetDescriptions();
        await loadPublicAssets();
      });
    }
  }

  function setEpisodeScriptStatus(text, kind = "") {
    if (!els.episodeScriptStatus) return;
    els.episodeScriptStatus.textContent = text;
    if (kind) els.episodeScriptStatus.dataset.state = kind;
    else delete els.episodeScriptStatus.dataset.state;
  }

  function episodeScriptSnapshot() {
    return {
      project: currentProjectKey(),
      episode: state.activeEpisode || "",
      text: els.episodeScriptText ? els.episodeScriptText.value : "",
    };
  }

  function queueEpisodeScriptSave(snapshot) {
    if (!snapshot || !snapshot.episode || !snapshot.project) {
      return Promise.resolve();
    }
    const seq = state.scriptSaveSeq + 1;
    state.scriptSaveSeq = seq;
    setEpisodeScriptStatus("保存中…", "saving");
    const task = async () => {
      try {
        await api("/api/episodes/script", {
          method: "POST",
          body: {
            episode: snapshot.episode,
            script_text: snapshot.text,
          },
        });
        if (
          snapshot.project !== currentProjectKey() ||
          snapshot.episode !== state.activeEpisode ||
          seq !== state.scriptSaveSeq ||
          !els.episodeScriptText ||
          els.episodeScriptText.value !== snapshot.text
        ) {
          return;
        }
        state.scriptDirty = false;
        setEpisodeScriptStatus(`已保存 · ${snapshot.episode}`, "saved");
      } catch (error) {
        if (
          snapshot.project !== currentProjectKey() ||
          snapshot.episode !== state.activeEpisode ||
          seq !== state.scriptSaveSeq
        ) {
          return;
        }
        setEpisodeScriptStatus("保存失败", "error");
        setNotice(
          `剧本保存失败：${error instanceof Error ? error.message : String(error)}`,
          "error"
        );
      }
    };
    state.scriptSaveChain = state.scriptSaveChain.then(task, task);
    return state.scriptSaveChain;
  }

  function scheduleEpisodeScriptSave() {
    state.scriptDirty = true;
    if (state.scriptTimer) window.clearTimeout(state.scriptTimer);
    setEpisodeScriptStatus("未保存", "dirty");
    state.scriptTimer = window.setTimeout(() => {
      state.scriptTimer = null;
      queueEpisodeScriptSave(episodeScriptSnapshot());
    }, episodeScriptSaveDelay);
  }

  function flushEpisodeScript() {
    if (state.scriptTimer) {
      window.clearTimeout(state.scriptTimer);
      state.scriptTimer = null;
    }
    if (state.scriptDirty) queueEpisodeScriptSave(episodeScriptSnapshot());
    return state.scriptSaveChain;
  }

  function setEpisodeScriptMode(mode) {
    const next = mode === "preview" ? "preview" : "edit";
    state.scriptPreviewMode = next;
    if (els.episodeScriptPanel) {
      els.episodeScriptPanel.dataset.scriptMode = next;
    }
    if (els.episodeScriptPreviewToggle) {
      els.episodeScriptPreviewToggle.setAttribute(
        "aria-pressed",
        String(next === "preview")
      );
    }
    if (els.episodeScriptEditToggle) {
      els.episodeScriptEditToggle.setAttribute(
        "aria-pressed",
        String(next === "edit")
      );
    }
    if (next === "preview") renderEpisodeScriptPreview();
  }

  const MARKDOWN_LIMITS = Object.freeze({
    sourceChars: 200000,
    lines: 2000,
    inlineChars: 4000,
    nodes: 4000,
    depth: 3,
  });

  function sanitizeMarkdownSource(value) {
    const text = String(value === null || value === undefined ? "" : value)
      .replace(/\r\n?/g, "\n")
      .replace(/\u0000/g, "");
    return text.length > MARKDOWN_LIMITS.sourceChars
      ? text.slice(0, MARKDOWN_LIMITS.sourceChars)
      : text;
  }

  function appendMarkdownInline(parent, value, depth = 0) {
    const text = String(value === null || value === undefined ? "" : value);
    if (!text) return;
    if (depth >= MARKDOWN_LIMITS.depth) {
      parent.append(document.createTextNode(text));
      return;
    }
    let index = 0;
    let buffer = "";
    const flush = () => {
      if (!buffer) return;
      parent.append(document.createTextNode(buffer));
      buffer = "";
    };
    while (index < text.length) {
      const char = text[index];
      if (char === "`") {
        const close = text.indexOf("`", index + 1);
        if (close > index + 1) {
          flush();
          const code = el("code");
          code.textContent = text.slice(index + 1, close);
          parent.append(code);
          index = close + 1;
          continue;
        }
      }
      if (char === "*" || char === "_") {
        const strongMarker = char + char;
        const strong = text.startsWith(strongMarker, index);
        const marker = strong ? strongMarker : char;
        const close = text.indexOf(marker, index + marker.length);
        if (close > index + marker.length) {
          const inner = text.slice(index + marker.length, close);
          if (inner.trim()) {
            flush();
            const node = el(strong ? "strong" : "em");
            appendMarkdownInline(node, inner, depth + 1);
            parent.append(node);
            index = close + marker.length;
            continue;
          }
        }
      }
      buffer += char;
      index += 1;
    }
    flush();
  }

  function markdownFenceMarker(line) {
    const match = /^\s{0,3}(```+|~~~+)/.exec(line);
    return match ? match[1][0] : "";
  }

  function markdownRule(line) {
    return /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line);
  }

  function markdownHeading(line) {
    const match = /^\s{0,3}(#{1,3})\s+(.*)$/.exec(line);
    if (!match) return null;
    return {
      level: match[1].length,
      text: match[2].replace(/\s+#+\s*$/, ""),
    };
  }

  function markdownQuote(line) {
    const match = /^\s{0,3}>\s?(.*)$/.exec(line);
    return match ? match[1] : null;
  }

  function markdownList(line) {
    const unordered = /^\s{0,3}[-+*]\s+(.*)$/.exec(line);
    if (unordered) return { ordered: false, text: unordered[1] };
    const ordered = /^\s{0,3}\d{1,4}[.)]\s+(.*)$/.exec(line);
    if (ordered) return { ordered: true, text: ordered[1] };
    return null;
  }

  function markdownStartsBlock(line) {
    return Boolean(
      markdownFenceMarker(line) ||
      markdownRule(line) ||
      markdownHeading(line) ||
      markdownQuote(line) !== null ||
      markdownList(line)
    );
  }

  function renderMarkdownInto(container, value) {
    if (!container) return;
    const source = sanitizeMarkdownSource(value);
    const lines = source.split("\n");
    const total = Math.min(lines.length, MARKDOWN_LIMITS.lines);
    const lineAt = (position) =>
      lines[position].slice(0, MARKDOWN_LIMITS.inlineChars);
    let index = 0;
    let nodes = 0;
    const spend = () => {
      nodes += 1;
      return nodes < MARKDOWN_LIMITS.nodes;
    };
    while (index < total) {
      const line = lineAt(index);
      if (!line.trim()) {
        index += 1;
        continue;
      }

      const fence = markdownFenceMarker(line);
      if (fence) {
        const closeFence = fence === "`"
          ? /^\s{0,3}`{3,}\s*$/
          : /^\s{0,3}~{3,}\s*$/;
        const parts = [];
        index += 1;
        while (index < total && parts.length < 400) {
          const current = lineAt(index);
          index += 1;
          if (closeFence.test(current)) break;
          parts.push(current);
        }
        const pre = el("pre");
        const code = el("code");
        code.textContent = parts.join("\n");
        pre.append(code);
        container.append(pre);
        if (!spend()) return;
        continue;
      }

      if (markdownRule(line)) {
        container.append(el("hr"));
        index += 1;
        if (!spend()) return;
        continue;
      }

      const heading = markdownHeading(line);
      if (heading) {
        const node = el(`h${heading.level}`);
        appendMarkdownInline(node, heading.text);
        container.append(node);
        index += 1;
        if (!spend()) return;
        continue;
      }

      const quoteText = markdownQuote(line);
      if (quoteText !== null) {
        const quote = el("blockquote");
        while (index < total && quote.children.length < 200) {
          const current = lineAt(index);
          const nested = markdownQuote(current);
          if (nested === null) break;
          const paragraph = el("p");
          appendMarkdownInline(paragraph, nested);
          quote.append(paragraph);
          index += 1;
          if (!spend()) break;
        }
        container.append(quote);
        continue;
      }

      const listItem = markdownList(line);
      if (listItem) {
        const list = el(listItem.ordered ? "ol" : "ul");
        while (index < total && list.children.length < 500) {
          const current = lineAt(index);
          const item = markdownList(current);
          if (!item || item.ordered !== listItem.ordered) break;
          const entry = el("li");
          appendMarkdownInline(entry, item.text);
          list.append(entry);
          index += 1;
          if (!spend()) break;
        }
        container.append(list);
        if (nodes >= MARKDOWN_LIMITS.nodes) return;
        continue;
      }

      const paragraphLines = [];
      while (index < total && paragraphLines.length < 200) {
        const current = lineAt(index);
        if (!current.trim()) break;
        if (paragraphLines.length > 0 && markdownStartsBlock(current)) break;
        paragraphLines.push(current.trim());
        index += 1;
      }
      if (paragraphLines.length === 0) {
        index += 1;
        continue;
      }
      const paragraph = el("p");
      appendMarkdownInline(paragraph, paragraphLines.join(" "));
      container.append(paragraph);
      if (!spend()) return;
    }
    if (lines.length > total) {
      container.append(el("p", "hint", "预览已截断。"));
    }
  }

  function renderEpisodeScriptPreview() {
    if (!els.episodeScriptPreview) return;
    clear(els.episodeScriptPreview);
    renderMarkdownInto(
      els.episodeScriptPreview,
      els.episodeScriptText ? els.episodeScriptText.value : ""
    );
  }

  function resetEpisodeScriptView() {
    state.scriptLoadSeq += 1;
    state.scriptSaveSeq += 1;
    state.scriptDirty = false;
    if (state.scriptTimer) {
      window.clearTimeout(state.scriptTimer);
      state.scriptTimer = null;
    }
    if (els.episodeScriptText) els.episodeScriptText.value = "";
    if (els.episodeScriptPreview) clear(els.episodeScriptPreview);
    setEpisodeScriptMode("edit");
    setEpisodeScriptStatus("未载入");
  }

  async function loadEpisodeScript() {
    const episode = state.activeEpisode || "";
    const project = currentProjectKey();
    if (!episode) {
      setEpisodeScriptStatus("未载入");
      return;
    }
    const seq = state.scriptLoadSeq + 1;
    state.scriptLoadSeq = seq;
    setEpisodeScriptStatus("载入中…", "loading");
    try {
      const data = await api(
        `/api/episodes/script?episode=${encodeURIComponent(episode)}`
      );
      if (
        seq !== state.scriptLoadSeq ||
        episode !== state.activeEpisode ||
        project !== currentProjectKey()
      ) {
        return;
      }
      if (!els.episodeScriptText) return;
      els.episodeScriptText.value =
        data && typeof data.script_text === "string" ? data.script_text : "";
      renderEpisodeScriptPreview();
      state.scriptDirty = false;
      setEpisodeScriptStatus(`已载入 · ${episode}`, "saved");
    } catch (error) {
      if (seq !== state.scriptLoadSeq) return;
      setEpisodeScriptStatus("载入失败", "error");
      setNotice(
        `剧本载入失败：${error instanceof Error ? error.message : String(error)}`,
        "error"
      );
    }
  }

  async function closeEpisodeScriptPanel() {
    if (!els.episodeScriptPanel) return;
    await flushEpisodeScript();
    els.episodeScriptPanel.hidden = true;
    const workspace = $("script-workspace");
    if (workspace) delete workspace.dataset.scriptOpen;
    if (els.toggleEpisodeScript) {
      els.toggleEpisodeScript.setAttribute("aria-expanded", "false");
    }
  }

  async function openEpisodeScriptPanel() {
    if (!els.episodeScriptPanel) return;
    await flushPublicAssetDescriptions();
    closePublicAssetsPanel();
    els.episodeScriptPanel.hidden = false;
    const workspace = $("script-workspace");
    if (workspace) workspace.dataset.scriptOpen = "true";
    if (els.toggleEpisodeScript) {
      els.toggleEpisodeScript.setAttribute("aria-expanded", "true");
    }
    if (!state.scriptDirty) await loadEpisodeScript();
  }

  async function toggleEpisodeScript() {
    if (!els.episodeScriptPanel) return;
    if (!els.episodeScriptPanel.hidden) {
      await closeEpisodeScriptPanel();
      return;
    }
    await openEpisodeScriptPanel();
  }

  function setPublicAssetsStatus(text, kind = "") {
    if (!els.publicAssetsStatus) return;
    els.publicAssetsStatus.textContent = text;
    if (kind) els.publicAssetsStatus.dataset.state = kind;
    else delete els.publicAssetsStatus.dataset.state;
  }

  function syncPublicAssetCategories() {
    if (!els.publicAssetFilter) return;
    els.publicAssetFilter
      .querySelectorAll("[data-public-asset-category]")
      .forEach((button) => {
        button.setAttribute(
          "aria-pressed",
          String(
            button.dataset.publicAssetCategory === state.publicAssetCategory
          )
        );
      });
    if (els.publicAssetCategory) {
      els.publicAssetCategory.value = state.publicAssetCategory;
    }
  }

  function syncPublicAssetControls() {
    const busy = state.publicAssetBusy;
    if (els.extractPublicAssets) els.extractPublicAssets.disabled = busy;
    if (els.newPublicAsset) els.newPublicAsset.disabled = busy;
    if (els.publicAssetCreate) els.publicAssetCreate.disabled = busy;
    if (els.publicAssetName) els.publicAssetName.disabled = busy;
    if (els.publicAssetCategory) els.publicAssetCategory.disabled = busy;
  }

  function setPublicAssetRowState(id, text, kind = "") {
    if (!els.publicAssetList) return;
    const row = els.publicAssetList.querySelector(
      `[data-public-asset-id="${id}"]`
    );
    const status = row
      ? row.querySelector("[data-public-asset-state]")
      : null;
    if (!status) return;
    status.textContent = text;
    if (kind) status.dataset.state = kind;
    else delete status.dataset.state;
  }

  function clearPublicAssetTimer(id) {
    const timer = state.publicAssetSaveTimers.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      state.publicAssetSaveTimers.delete(id);
    }
  }

  function publicAssetById(id) {
    return state.publicAssets.find((asset) => asset.id === id) || null;
  }

  function queuePublicAssetSave(id) {
    const asset = publicAssetById(id);
    const project = currentProjectKey();
    if (!asset || !project) return Promise.resolve();
    const description = String(asset.description || "");
    const pending = state.publicAssetPending.get(id);
    if (
      pending &&
      pending.project === project &&
      pending.description === description &&
      pending.seq === state.publicAssetSaveSeq.get(id)
    ) {
      return state.publicAssetSaveChain;
    }
    const seq = (state.publicAssetSaveSeq.get(id) || 0) + 1;
    state.publicAssetSaveSeq.set(id, seq);
    const snapshot = { project, id, description, seq };
    state.publicAssetPending.set(id, snapshot);
    setPublicAssetRowState(id, "保存中…", "saving");
    const task = async () => {
      if (snapshot.project !== currentProjectKey()) {
        return;
      }
      try {
        const saved = await api("/api/public-assets/patch", {
          method: "POST",
          body: { id: snapshot.id, description: snapshot.description },
        });
        if (
          snapshot.project !== currentProjectKey() ||
          seq !== state.publicAssetSaveSeq.get(id)
        ) {
          return;
        }
        const current = publicAssetById(id);
        if (!current) return;
        if (saved && "thumbnail_url" in saved) {
          current.thumbnail_url = saved.thumbnail_url;
        }
        if (String(current.description || "") !== snapshot.description) {
          return;
        }
        state.publicAssetDirty.delete(id);
        setPublicAssetRowState(id, "已保存", "saved");
      } catch (error) {
        if (
          snapshot.project !== currentProjectKey() ||
          seq !== state.publicAssetSaveSeq.get(id)
        ) {
          return;
        }
        const current = publicAssetById(id);
        if (current && String(current.description || "") === snapshot.description) {
          setPublicAssetRowState(id, "保存失败", "error");
          setNotice(
            `资产描述保存失败：${error instanceof Error ? error.message : String(error)}`,
            "error"
          );
        }
      } finally {
        const latest = state.publicAssetPending.get(id);
        if (latest && latest.seq === snapshot.seq) {
          state.publicAssetPending.delete(id);
        }
      }
    };
    state.publicAssetSaveChain = state.publicAssetSaveChain.then(task, task);
    return state.publicAssetSaveChain;
  }

  function schedulePublicAssetSave(id) {
    clearPublicAssetTimer(id);
    const timer = window.setTimeout(() => {
      state.publicAssetSaveTimers.delete(id);
      queuePublicAssetSave(id);
    }, publicAssetSaveDelay);
    state.publicAssetSaveTimers.set(id, timer);
  }

  async function flushPublicAssetDescriptions() {
    for (const id of Array.from(state.publicAssetSaveTimers.keys())) {
      clearPublicAssetTimer(id);
    }
    const dirty = Array.from(state.publicAssetDirty);
    const pending = dirty.map((id) => queuePublicAssetSave(id));
    if (pending.length > 0) await Promise.all(pending);
  }

  function renderPublicAssets() {
    if (!els.publicAssetList) return;
    clear(els.publicAssetList);
    const visible = state.publicAssets.filter(
      (asset) => asset.category === state.publicAssetCategory
    );
    if (els.publicAssetEmpty) {
      els.publicAssetEmpty.hidden = visible.length > 0;
    }
    for (const asset of visible) {
      const item = el("li", "public-asset");
      item.dataset.publicAssetId = asset.id;
      const head = el("div", "public-asset-head");
      const thumb = el("div", "public-asset-thumb");
      const thumbnail = String(asset.thumbnail_url || "");
      if (thumbnail.startsWith("/") && !thumbnail.startsWith("//")) {
        const image = el("img");
        image.src = thumbnail;
        image.alt = "";
        image.loading = "lazy";
        thumb.append(image);
      } else {
        thumb.append(el("span", "", "无图"));
      }
      const meta = el("div", "public-asset-meta");
      meta.append(el("span", "public-asset-name", asset.name || "未命名"));
      const rowState = el(
        "span",
        "public-asset-state",
        state.publicAssetDirty.has(asset.id)
          ? state.publicAssetPending.has(asset.id)
            ? "保存中…"
            : "未保存"
          : "已保存"
      );
      rowState.dataset.publicAssetState = "";
      if (state.publicAssetDirty.has(asset.id)) {
        rowState.dataset.state = state.publicAssetPending.has(asset.id)
          ? "saving"
          : "dirty";
      } else {
        rowState.dataset.state = "saved";
      }
      meta.append(rowState);
      head.append(thumb, meta);

      const textarea = el("textarea", "public-asset-description");
      textarea.rows = 2;
      textarea.maxLength = 2000;
      textarea.value = String(asset.description || "");
      textarea.placeholder = "描述…";
      textarea.setAttribute("aria-label", `${asset.name || "资产"}描述`);
      textarea.dataset.publicAssetDescription = "";
      textarea.addEventListener("input", () => {
        const current = publicAssetById(asset.id);
        if (!current) return;
        current.description = textarea.value;
        state.publicAssetDirty.add(asset.id);
        setPublicAssetRowState(asset.id, "未保存", "dirty");
        schedulePublicAssetSave(asset.id);
      });
      textarea.addEventListener("blur", () => {
        if (!state.publicAssetDirty.has(asset.id)) return;
        clearPublicAssetTimer(asset.id);
        run(() => queuePublicAssetSave(asset.id));
      });

      item.append(head, textarea);
      els.publicAssetList.append(item);
    }
  }

  async function loadPublicAssets() {
    const project = currentProjectKey();
    const seq = state.publicAssetLoadSeq + 1;
    state.publicAssetLoadSeq = seq;
    state.publicAssetLoadBusy = true;
    setPublicAssetsStatus("载入中…", "loading");
    try {
      const data = await api("/api/public-assets");
      if (seq !== state.publicAssetLoadSeq || project !== currentProjectKey()) {
        return;
      }
      const items = data && Array.isArray(data.assets) ? data.assets : [];
      const previous = new Map(
        state.publicAssets.map((asset) => [asset.id, asset])
      );
      state.publicAssets = items
        .map((item) => {
          const next = {
            id: String(item && item.id ? item.id : ""),
            category: String(item && item.category ? item.category : ""),
            name: String(item && item.name ? item.name : ""),
            description:
              item && typeof item.description === "string"
                ? item.description
                : "",
            selected_asset_id:
              item && item.selected_asset_id ? item.selected_asset_id : null,
            thumbnail_url:
              item && item.thumbnail_url ? item.thumbnail_url : null,
          };
          const prev = previous.get(next.id);
          if (prev) next.description = prev.description;
          return next;
        })
        .filter((asset) => asset.id);
      renderPublicAssets();
      setPublicAssetsStatus(`${state.publicAssets.length} 项`, "ready");
    } catch (error) {
      if (seq !== state.publicAssetLoadSeq || project !== currentProjectKey()) {
        return;
      }
      setPublicAssetsStatus("载入失败", "error");
      setNotice(
        `资产载入失败：${error instanceof Error ? error.message : String(error)}`,
        "error"
      );
    } finally {
      if (seq === state.publicAssetLoadSeq) {
        state.publicAssetLoadBusy = false;
      }
    }
  }

  async function extractPublicAssets() {
    if (state.publicAssetBusy) return;
    const project = currentProjectKey();
    state.publicAssetBusy = true;
    syncPublicAssetControls();
    setPublicAssetsStatus("提取中…", "loading");
    try {
      const result = await api("/api/public-assets/extract", {
        method: "POST",
        body: {},
      });
      if (project !== currentProjectKey()) return;
      await loadPublicAssets();
      const count =
        result && Number.isFinite(Number(result.created_count))
          ? Number(result.created_count)
          : 0;
      setNotice(`已从分镜提取 ${count} 个资产。`, "ok");
    } finally {
      state.publicAssetBusy = false;
      syncPublicAssetControls();
    }
  }

  function closePublicAssetForm() {
    if (!els.publicAssetForm) return;
    els.publicAssetForm.hidden = true;
    if (els.publicAssetName) els.publicAssetName.value = "";
  }

  function openPublicAssetForm() {
    if (!els.publicAssetForm) return;
    els.publicAssetForm.hidden = false;
    if (els.publicAssetCategory) {
      els.publicAssetCategory.value = state.publicAssetCategory;
    }
    if (els.publicAssetName) {
      els.publicAssetName.value = "";
      els.publicAssetName.focus();
    }
  }

  function togglePublicAssetForm() {
    if (!els.publicAssetForm) return;
    if (!els.publicAssetForm.hidden) {
      closePublicAssetForm();
      return;
    }
    openPublicAssetForm();
  }

  async function createPublicAsset(event) {
    if (event) event.preventDefault();
    if (state.publicAssetBusy) return;
    const name = els.publicAssetName
      ? els.publicAssetName.value.trim()
      : "";
    if (!name) {
      setNotice("请输入资产名称。", "copper");
      if (els.publicAssetName) els.publicAssetName.focus();
      return;
    }
    const category = els.publicAssetCategory
      ? els.publicAssetCategory.value
      : state.publicAssetCategory;
    const project = currentProjectKey();
    state.publicAssetBusy = true;
    syncPublicAssetControls();
    try {
      const created = await api("/api/public-assets/create", {
        method: "POST",
        body: { category, name },
      });
      if (project !== currentProjectKey()) return;
      if (created && created.category) {
        state.publicAssetCategory = created.category;
      }
      closePublicAssetForm();
      syncPublicAssetCategories();
      await loadPublicAssets();
      setNotice(`已新建资产：${name}`, "ok");
    } finally {
      state.publicAssetBusy = false;
      syncPublicAssetControls();
    }
  }

  async function closePublicAssetsPanel() {
    if (!els.publicAssetsPanel) return;
    els.publicAssetsPanel.hidden = true;
    const workspace = $("script-workspace");
    if (workspace) delete workspace.dataset.assetsOpen;
    if (els.togglePublicAssets) {
      els.togglePublicAssets.setAttribute("aria-expanded", "false");
    }
  }

  async function openPublicAssetsPanel() {
    if (!els.publicAssetsPanel) return;
    if (els.episodeScriptPanel && !els.episodeScriptPanel.hidden) {
      await closeEpisodeScriptPanel();
    }
    els.publicAssetsPanel.hidden = false;
    const workspace = $("script-workspace");
    if (workspace) workspace.dataset.assetsOpen = "true";
    if (els.togglePublicAssets) {
      els.togglePublicAssets.setAttribute("aria-expanded", "true");
    }
    syncPublicAssetCategories();
    syncPublicAssetControls();
    if (!state.publicAssetLoadBusy) await loadPublicAssets();
  }

  async function togglePublicAssets() {
    if (!els.publicAssetsPanel) return;
    if (!els.publicAssetsPanel.hidden) {
      await flushPublicAssetDescriptions();
      await closePublicAssetsPanel();
      return;
    }
    await openPublicAssetsPanel();
  }

  function resetPublicAssetView() {
    state.publicAssetLoadSeq += 1;
    state.publicAssetLoadBusy = false;
    state.publicAssetBusy = false;
    for (const id of Array.from(state.publicAssetSaveTimers.keys())) {
      clearPublicAssetTimer(id);
    }
    state.publicAssetSaveSeq.clear();
    state.publicAssetPending.clear();
    state.publicAssetDirty.clear();
    state.publicAssets = [];
    state.publicAssetCategory = "character";
    closePublicAssetForm();
    closePublicAssetsPanel();
    syncPublicAssetCategories();
    syncPublicAssetControls();
    renderPublicAssets();
    setPublicAssetsStatus("未载入");
  }

  async function readEpisodeScriptFile() {
    if (!els.episodeScriptFile) return;
    const file = els.episodeScriptFile.files
      ? els.episodeScriptFile.files[0]
      : null;
    if (!file) return;
    const suffix = String(file.name || "").slice(
      String(file.name || "").lastIndexOf(".")
    ).toLowerCase();
    if (!SCRIPT_FILE_SUFFIXES.has(suffix)) {
      setNotice("剧本文件只支持 .txt 或 .md。", "copper");
      els.episodeScriptFile.value = "";
      return;
    }
    try {
      const raw = await file.text();
      if (!els.episodeScriptText) return;
      els.episodeScriptText.value = String(raw).replace(/^\ufeff/, "");
      scheduleEpisodeScriptSave();
      setEpisodeScriptStatus("文件已载入 · 待保存", "dirty");
      if (suffix === ".md") {
        setEpisodeScriptMode("preview");
      } else if (state.scriptPreviewMode === "preview") {
        renderEpisodeScriptPreview();
      }
    } catch (error) {
      setNotice(
        `剧本文件读取失败：${error instanceof Error ? error.message : String(error)}`,
        "error"
      );
    } finally {
      els.episodeScriptFile.value = "";
    }
  }

  async function loadEpisodes() {
    const catalog = await api("/api/episodes");
    state.episodes = Array.isArray(catalog && catalog.episodes)
      ? catalog.episodes
      : [];
    if (catalog && catalog.active_episode) {
      state.activeEpisode = catalog.active_episode;
    }
    renderEpisodeSelect();
  }

  function clearEpisodeView() {
    invalidateImportPreview("分集已切换，请重新预览；尚未写入任何镜头。");
    state.importFile = null;
    if (els.storyboardImportFile) els.storyboardImportFile.value = "";
    resetEpisodeScriptView();
    state.activeShot = null;
    state.activeShotId = null;
    state.previewTakeId = null;
    state.shots = [];
    state.storyboardDrafts.clear();
    state.delivery = null;
    resetHistory();
    closeCompare();
    renderShotList();
    renderStoryboard();
    resetStage();
  }

  async function selectEpisode(id) {
    const requested = String(id || "");
    if (!requested || requested === state.activeEpisode || state.episodeBusy) {
      renderEpisodeSelect();
      return;
    }
    if (els.archiveDialog && els.archiveDialog.open && !state.archiveBusy) {
      els.archiveDialog.close();
    }
    try {
      await flushWorkbenchEdits();
    } catch (error) {
      renderEpisodeSelect();
      throw error;
    }
    const previous = state.activeEpisode;
    state.episodeBusy = true;
    syncEpisodeControls();
    clearEpisodeView();
    renderEpisodeSelect();
    try {
      const result = await api("/api/episodes/select", {
        method: "POST",
        body: { id: requested },
      });
      state.activeEpisode =
        result && result.active_episode ? result.active_episode : requested;
      renderEpisodeSelect();
      await loadShots();
      await refreshImageWorkspaceEpisode();
      await renderDelivery();
      if (els.episodeScriptPanel && !els.episodeScriptPanel.hidden) {
        await loadEpisodeScript();
      }
      setNotice(`已切换到分集 ${state.activeEpisode}。`, "ok");
    } catch (error) {
      state.activeEpisode = previous;
      try {
        await loadShots();
        await refreshImageWorkspaceEpisode();
        await renderDelivery();
      } catch (reloadError) {
        // Keep the original failure visible; the next boot will resync.
      }
      throw error;
    } finally {
      state.episodeBusy = false;
      syncEpisodeControls();
      renderEpisodeSelect();
    }
  }

  function episodeIdMessage(value) {
    const text = String(value || "").trim();
    if (!text) return "请输入分集 ID。";
    if (!/^EP[0-9]{2,4}$/.test(text)) {
      return "分集 ID 必须形如 EP01（EP 加 2 到 4 位数字）。";
    }
    return "";
  }

  function showNewEpisodeError(message) {
    if (!els.newEpisodeError) return;
    els.newEpisodeError.textContent = message || "";
    els.newEpisodeError.hidden = !message;
    if (els.newEpisodeId) {
      if (message) {
        els.newEpisodeId.setAttribute("aria-invalid", "true");
      } else {
        els.newEpisodeId.removeAttribute("aria-invalid");
      }
    }
  }

  async function createEpisode() {
    if (state.episodeBusy || state.importBusy) return;
    const id = els.newEpisodeId.value.trim();
    const message = episodeIdMessage(id);
    if (message) {
      showNewEpisodeError(message);
      els.newEpisodeId.focus();
      return;
    }
    showNewEpisodeError("");
    state.episodeBusy = true;
    syncEpisodeControls();
    try {
      const created = await api("/api/episodes", {
        method: "POST",
        body: { id },
      });
      const createdId = created && created.id ? created.id : id;
      els.newEpisodeDialog.close();
      els.newEpisodeId.value = "";
      await loadEpisodes();
      state.episodeBusy = false;
      syncEpisodeControls();
      await selectEpisode(createdId);
      setNotice(`已创建分集 ${createdId}。`, "ok");
    } finally {
      state.episodeBusy = false;
      syncEpisodeControls();
    }
  }

  function clearStoryboardImportFile() {
    state.importFile = null;
    if (els.storyboardImportFile) els.storyboardImportFile.value = "";
  }

  function invalidateImportPreview(message) {
    state.importPreviewSeq += 1;
    state.importPreview = null;
    if (els.storyboardImportReport) {
      clear(els.storyboardImportReport);
      if (message) {
        els.storyboardImportReport.append(el("p", "hint", message));
      }
    }
    syncImportControls();
  }

  function renderImportReport(data, options = {}) {
    const report = els.storyboardImportReport;
    if (!report) return;
    clear(report);
    const rows = Array.isArray(data && data.rows) ? data.rows : [];
    const errors = Array.isArray(data && data.errors) ? data.errors : [];
    const created = Number(data && data.created_count) || 0;
    const episode = options.episode || state.activeEpisode || "未载入";
    let summary;
    if (options.committed) {
      summary = data && data.ok
        ? `已创建 ${created} 个镜头 · 分集 ${episode} · 共 ${rows.length} 行`
        : `未写入任何镜头 · 分集 ${episode} · ${errors.length} 个行错误`;
    } else if (data && data.ok) {
      summary = `预览通过 · 分集 ${episode} · 共 ${rows.length} 行，待确认后写入`;
    } else {
      summary = `预览未通过 · 分集 ${episode} · ${errors.length} 个行错误，未写入任何镜头`;
    }
    report.append(el("p", "import-summary", summary));

    if (errors.length > 0) {
      const group = el("div", "import-group");
      group.append(el("h3", "", `行错误 · ${errors.length}`));
      for (const error of errors) {
        const line = error && error.line ? `第 ${error.line} 行` : "整体";
        const message = error && error.message
          ? String(error.message).replace(/^line [0-9]+:\s*/, "")
          : "未知错误";
        group.append(el("p", "import-error", `${line} · ${message}`));
      }
      report.append(group);
    }

    const groups = new Map();
    for (const row of rows) {
      const key = row && row.episode ? String(row.episode) : "未标分集";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(row);
    }
    for (const [key, items] of groups) {
      const group = el("div", "import-group");
      group.append(el("h3", "", `${key} · ${items.length} 行`));
      for (const row of items) {
        const line = row && row.line ? `第 ${row.line} 行` : "—";
        const number =
          row && row.shot_number ? String(row.shot_number) : "未标镜号";
        const description =
          row && row.description ? String(row.description) : "无描述";
        const entry = el("div", "import-row");
        entry.append(
          el("span", "", line),
          el("span", "", `镜号 ${number} · ${description}`)
        );
        group.append(entry);
      }
      report.append(group);
    }
    if (rows.length === 0 && errors.length === 0 && !(data && data.ok)) {
      report.append(el("p", "hint", "没有可导入的行。"));
    }
    syncImportControls();
  }

  function openStoryboardImport() {
    if (state.episodeBusy || state.importBusy) {
      setNotice("分集操作尚未完成，请稍后再导入。", "copper");
      return;
    }
    state.importPreview = null;
    clearStoryboardImportFile();
    if (els.storyboardImportText) els.storyboardImportText.value = "";
    if (els.storyboardImportReport) clear(els.storyboardImportReport);
    syncImportControls();
    if (!els.storyboardImportDialog.open) els.storyboardImportDialog.showModal();
    if (els.storyboardImportText) els.storyboardImportText.focus();
  }

  function importFileSuffix(name) {
    const text = String(name || "");
    const index = text.lastIndexOf(".");
    return index >= 0 ? text.slice(index).toLowerCase() : "";
  }

  function readImportFileData(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(reader.error || new Error("文件读取失败"));
      reader.onload = () => resolve(String(reader.result || ""));
      reader.readAsDataURL(file);
    });
  }

  async function chooseStoryboardImportFile() {
    const files = els.storyboardImportFile
      ? els.storyboardImportFile.files
      : null;
    const file = files && files[0];
    if (!file) return;
    const suffix = importFileSuffix(file.name);
    if (!IMPORT_FILE_SUFFIXES.has(suffix)) {
      setNotice("分镜文件只支持 xlsx/csv/tsv/txt/md。", "copper");
      els.storyboardImportFile.value = "";
      return;
    }
    if (file.size > IMPORT_FILE_MAX_BYTES) {
      setNotice("分镜文件不能超过 700 KiB。", "error");
      els.storyboardImportFile.value = "";
      return;
    }
    const seq = state.importPreviewSeq + 1;
    state.importPreviewSeq = seq;
    try {
      const dataUrl = await readImportFileData(file);
      if (seq !== state.importPreviewSeq) return;
      const comma = dataUrl.indexOf(",");
      if (comma < 0) throw new Error("文件编码无效");
      state.importFile = {
        filename: file.name,
        file_base64: dataUrl.slice(comma + 1),
        size: file.size,
      };
      if (els.storyboardImportText) els.storyboardImportText.value = "";
      invalidateImportPreview(
        `已选择文件 ${file.name} · ${Math.ceil(file.size / 1024)} KiB；请预览后确认。`
      );
    } catch (error) {
      state.importFile = null;
      if (els.storyboardImportFile) els.storyboardImportFile.value = "";
      invalidateImportPreview(
        `文件读取失败：${error instanceof Error ? error.message : String(error)}`
      );
      setNotice("分镜文件读取失败。", "error");
    }
  }

  async function previewStoryboardImport() {
    if (state.episodeBusy || state.importBusy) return;
    if (!state.activeEpisode) {
      setNotice("当前分集未载入，暂不能预览导入。", "copper");
      return;
    }
    const payload = captureImportPreviewPayload();
    const episode = payload.episode;
    const seq = state.importPreviewSeq + 1;
    state.importPreviewSeq = seq;
    state.importBusy = true;
    syncEpisodeControls();
    try {
      const body = { episode };
      if (payload.filename) {
        body.filename = payload.filename;
        body.file_base64 = payload.file_base64;
      } else {
        body.text = payload.text;
      }
      const result = await api("/api/storyboard/import/preview", {
        method: "POST",
        body,
      });
      const preview = {
        project: payload.project,
        episode,
        text: payload.filename ? "" : payload.text,
        filename: payload.filename || "",
        file_base64: payload.file_base64 || "",
        ok: Boolean(result && result.ok),
        rows: Array.isArray(result && result.rows) ? result.rows : [],
        errors: Array.isArray(result && result.errors) ? result.errors : [],
        created_count: 0,
      };
      if (
        seq !== state.importPreviewSeq ||
        !importPreviewMatchesCurrent({ ...preview, ok: true })
      ) {
        return;
      }
      state.importPreview = preview;
      renderImportReport(result, { episode });
      if (!result || !result.ok) {
        setNotice("预览未通过；未写入任何镜头。", "copper");
      }
    } catch (error) {
      if (seq === state.importPreviewSeq) {
        invalidateImportPreview("预览请求失败；未写入任何镜头，请重试。");
      }
      throw error;
    } finally {
      state.importBusy = false;
      syncEpisodeControls();
    }
  }

  async function commitStoryboardImport() {
    const preview = state.importPreview;
    if (state.episodeBusy || state.importBusy) return;
    if (!preview || !preview.ok || !importPreviewMatchesCurrent(preview)) {
      setNotice("请先对当前文本或文件与分集完成一次成功预览。", "copper");
      syncImportControls();
      return;
    }
    const capturedEpisode = preview.episode;
    const payload = { episode: capturedEpisode };
    if (preview.filename) {
      payload.filename = preview.filename;
      payload.file_base64 = preview.file_base64;
    } else {
      payload.text = preview.text;
    }
    state.importBusy = true;
    syncEpisodeControls();
    try {
      const result = await api("/api/storyboard/import/commit", {
        method: "POST",
        body: payload,
      });
      state.importPreview = null;
      renderImportReport(result, {
        committed: true,
        episode: capturedEpisode,
      });
      await loadShots();
      await renderDelivery();
      setNotice(
        `已导入 ${Number(result && result.created_count) || 0} 个镜头到 ${capturedEpisode}。`,
        "ok"
      );
    } catch (error) {
      if (error && error.status === 400 && error.data) {
        state.importPreview = null;
        renderImportReport(error.data, {
          committed: true,
          episode: capturedEpisode,
        });
        setNotice("导入未写入任何镜头；请按行错误修正后重新预览。", "error");
        return;
      }
      throw error;
    } finally {
      state.importBusy = false;
      syncEpisodeControls();
    }
  }

  function ensureSession() {
    if (state.token) return Promise.resolve(state.token);
    if (!state.sessionPromise) {
      state.sessionPromise = api("/api/session")
        .then((data) => {
          applySession(data);
          return state.token;
        })
        .catch((error) => {
          state.sessionPromise = null;
          setSessionUi("error", "会话 · 失败");
          throw error;
        });
    }
    return state.sessionPromise;
  }

  function bindOnboarding(session) {
    const canCreateProject = Boolean(session && session.create_project);
    els.projectCreateForm.hidden = !canCreateProject;
    els.projectCreateState.textContent = canCreateProject ? "可新建" : "只读";
    els.projectCreateHint.textContent = canCreateProject
      ? "新建会写入启动时指定的项目库，并在创建后自动重新载入。"
      : "当前会话未启用新建项目；打开已有项目仍使用 CLI。";

    els.projectCreateForm.addEventListener("submit", (event) => {
      event.preventDefault();
      const name = els.projectCreateName.value.trim();
      if (!name) return;
      const button = els.projectCreateForm.querySelector("button[type='submit']");
      button.disabled = true;
      run(async () => {
        try {
          await flushWorkbenchEdits();
          await api("/api/project/new", { method: "POST", body: { name } });
          window.location.reload();
        } finally {
          button.disabled = false;
        }
      });
    });

    els.shotCreateForm.addEventListener("submit", (event) => {
      event.preventDefault();
      const title = els.shotCreateTitle.value.trim();
      const afterShotId = state.activeShotId;
      const button = els.shotCreateForm.querySelector("button[type='submit']");
      if (state.trackedBusy) {
        setNotice("上一项镜头操作尚未完成。", "copper");
        return;
      }
      state.trackedBusy = true;
      syncTrackedControls();
      button.disabled = true;
      run(async () => {
        try {
          const body = {};
          if (title) body.title = title;
          if (afterShotId) body.after_shot_id = afterShotId;
          const shot = await api("/api/shots", {
            method: "POST",
            body,
          });
          els.shotCreateTitle.value = "";
          if (shot && shot.id) {
            rememberHistory({
              kind: "create",
              shotId: shot.id,
              label: shotLabel(shot),
            });
          }
          await loadShots();
          if (shot && shot.id) await selectShot(shot.id);
        } finally {
          button.disabled = false;
          state.trackedBusy = false;
          syncTrackedControls();
        }
      });
    });

    els.assetRegisterForm.addEventListener("submit", (event) => {
      event.preventDefault();
      const relativePath = els.assetRegisterPath.value.trim();
      if (!relativePath) return;
      const button = els.assetRegisterForm.querySelector("button[type='submit']");
      button.disabled = true;
      run(async () => {
        try {
          await api("/api/assets/register", {
            method: "POST",
            body: { relative_path: relativePath },
          });
          els.assetRegisterPath.value = "";
          await loadAssets();
          setNotice(`已登记：${relativePath}`, "ok");
        } finally {
          button.disabled = false;
        }
      });
    });
  }

  async function boot() {
    bindEvents();
    setWorkspace(document.body.dataset.workspace || "script");
    try {
      const session = await api("/api/session");
      applySession(session);
      bindOnboarding(session);
      const results = await Promise.allSettled([
        loadAssets(),
        showInbox(),
        renderDelivery(),
        loadEpisodes(),
      ]);
      const failed = results.find((result) => result.status === "rejected");
      if (failed) fail(failed.reason);
      await loadShots();
      if (!failed) {
        setNotice(`已连接本地项目：${session.project}`, "ok");
      }
    } catch (error) {
      setSessionUi("error", "会话 · 失败");
      fail(error);
    }
  }

  let thumbnailRefreshSeq = 0;

  async function refreshStoryboardThumbnails() {
    const capturedProject = currentProjectKey();
    const capturedEpisode = state.activeEpisode || "";
    const seq = (thumbnailRefreshSeq += 1);
    const latest = await api("/api/shots");
    if (seq !== thumbnailRefreshSeq) return;
    if (!Array.isArray(latest)) return;
    const thumbs = new Map();
    for (const item of latest) {
      if (item && item.id) thumbs.set(item.id, item);
    }
    for (const shot of state.shots) {
      const next = thumbs.get(shot.id);
      if (next && "thumbnail_url" in next) {
        shot.thumbnail_url = next.thumbnail_url;
      }
    }
    if (!els.storyboardBody) return;
    for (const row of els.storyboardBody.querySelectorAll(".storyboard-row")) {
      const shot = state.shots.find((item) => item.id === row.dataset.shotId);
      if (!shot) continue;
      const thumb = row.querySelector(".storyboard-thumb");
      if (!thumb) continue;
      const image = thumb.querySelector("img");
      if (shot.thumbnail_url) {
        if (image) {
          if (image.getAttribute("src") !== shot.thumbnail_url) {
            image.src = shot.thumbnail_url;
          }
        } else {
          const nextImage = el("img");
          nextImage.src = shot.thumbnail_url;
          nextImage.alt = "";
          nextImage.loading = "lazy";
          thumb.replaceChildren(nextImage);
        }
      } else if (image) {
        thumb.replaceChildren(el("span", "", "无图"));
      }
    }
  }

  async function loadShots() {
    const shots = await api("/api/shots");
    state.shots = Array.isArray(shots) ? shots : [];
    renderShotList();
    renderStoryboard();
    if (
      state.activeShot &&
      !state.shots.some((shot) => shot.id === state.activeShotId)
    ) {
      state.activeShot = null;
      state.activeShotId = null;
      state.previewTakeId = null;
      resetStage();
    }
    if (!state.activeShot && state.shots.length > 0) {
      await selectShot(state.shots[0].id);
    } else {
      updateShotHighlight();
    }
  }

  const pageSize = { shot: 8, version: 5, ref: 2 };

  function pageItems(items, key) {
    const size = pageSize[key];
    const count = Math.max(1, Math.ceil(items.length / size));
    const name = `${key}Page`;
    const page = Math.max(0, Math.min(count - 1, state[name]));
    state[name] = page;
    const nav = $(`${key}-pager`);
    if (nav) nav.hidden = count <= 1;
    for (const [suffix, disabled] of [["prev", !page], ["next", page + 1 >= count]]) {
      const button = $(`${key}-${suffix}`);
      button.disabled = disabled;
      if (!nav) button.hidden = count <= 1;
    }
    const number = $(`${key}-page`);
    number.textContent = `${page + 1} / ${count}`;
    if (!nav) number.hidden = count <= 1;
    return items.slice(page * size, (page + 1) * size);
  }

  function renderShotList() {
    clear(els.shotList);
    els.shotCount.textContent = String(state.shots.length);
    els.shotEmpty.hidden = state.shots.length > 0;
    for (const shot of pageItems(state.shots, "shot")) {
      const button = el("button", "shot-item");
      button.type = "button";
      button.dataset.id = shot.id;
      button.setAttribute("aria-current", shot.id === state.activeShotId ? "true" : "false");
      if (shot.latest_status === "draft") button.dataset.draft = "true";
      const order = el("span", "shot-order", shotNumber(shot));
      const title = el("span", "shot-title", storyboardTitleText(shot));
      const latest = shot.latest_version
        ? `V${shot.latest_version} · ${statusLabel(shot.latest_status)} · ${shot.take_count} 版`
        : "尚无版本";
      title.append(el("span", "shot-sub", latest));
      const edit = el(
        "span",
        "shot-edit",
        shot.edit_take_id ? "编辑已选" : "编辑未选"
      );
      button.append(order, title, edit);
      button.addEventListener("click", () => run(() => selectShot(shot.id)));
      els.shotList.append(button);
    }
    updateShotHighlight();
  }

  function updateShotHighlight() {
    const active = state.shots.find((shot) => shot.id === state.activeShotId);
    els.shotInsertHint.textContent = active ? `插入到 ${shotNumber(active)} 之后` : "未选镜头时在末尾新建";
    for (const button of els.shotList.querySelectorAll(".shot-item")) {
      button.setAttribute(
        "aria-current",
        button.dataset.id === state.activeShotId ? "true" : "false"
      );
    }
    updateStoryboardHighlight();
  }

  const storyboardEditableFields = [
    "description",
    "characters",
    "scene",
    "shot_size",
    "camera_move",
    "planned_duration",
    "narration",
    "audio_bgm",
    "notes",
  ];
  const storyboardColumnKeys = [
    "thumbnail",
    "description",
    "characters",
    "scene",
    "shot_size",
    "camera_move",
    "planned_duration",
    "narration",
    "audio_bgm",
    "notes",
  ];
  const storyboardSaveDelay = 550;
  const storyboardHiddenColumns = new Set();
  let storyboardFilterValue = "";
  let storyboardStatusValue = "all";
  let storyboardDragId = null;

  function storyboardText(value) {
    return value === null || value === undefined ? "" : String(value);
  }

  function storyboardFields(shot) {
    const choice = (value) => (value ? String(value) : "空");
    return {
      description: shot ? storyboardText(shot.description) : "",
      characters: shot ? storyboardText(shot.characters) : "",
      scene: shot ? storyboardText(shot.scene) : "",
      shot_size: choice(shot ? shot.shot_size : ""),
      camera_move: choice(shot ? shot.camera_move : ""),
      planned_duration:
        shot && shot.planned_duration !== null && shot.planned_duration !== undefined
          ? String(shot.planned_duration)
          : "",
      narration: shot ? storyboardText(shot.narration) : "",
      audio_bgm: shot ? storyboardText(shot.audio_bgm) : "",
      notes: shot ? storyboardText(shot.notes) : "",
    };
  }

  function storyboardFieldValue(source, key) {
    if (!source) return "";
    if (key === "planned_duration") {
      const raw = String(source[key] ?? "").trim();
      if (raw === "") return "";
      const value = Number(raw);
      return Number.isFinite(value) ? String(value) : raw;
    }
    return String(source[key] ?? "");
  }

  function storyboardDraftFor(shot) {
    const saved = storyboardFields(shot);
    let draft = state.storyboardDrafts.get(shot.id);
    if (!draft) {
      draft = {
        ...saved,
        dirty: false,
        saving: false,
        pending: {},
        timer: null,
        flushTimer: null,
      };
      state.storyboardDrafts.set(shot.id, draft);
    } else if (!draft.dirty && !draft.saving) {
      Object.assign(draft, saved);
    }
    return draft;
  }

  function updateStoryboardDirty(shot, draft) {
    const saved = storyboardFields(shot);
    draft.dirty = storyboardEditableFields.some(
      (key) => String(draft[key] ?? "") !== String(saved[key] ?? "")
    );
    if (draft.row) draft.row.dataset.dirty = String(draft.dirty);
  }

  function setStoryboardSaving(draft, saving) {
    draft.saving = saving;
    if (draft.row) draft.row.dataset.saving = String(saving);
  }

  function syncStoryboardSavedDescription(shotId, previous, next) {
    const draft = state.storyboardDrafts.get(shotId);
    if (!draft || draft.description !== previous) return;
    if (draft.descriptionInput && draft.descriptionInput.value !== previous) {
      draft.description = draft.descriptionInput.value;
      return;
    }
    draft.description = next;
    if (draft.descriptionInput) draft.descriptionInput.value = next;
    const shot = state.shots.find((item) => item.id === shotId);
    if (shot) updateStoryboardDirty(shot, draft);
    updateStoryboardTotal();
  }

  function storyboardChoice(choices, value, label) {
    const select = el("select");
    select.setAttribute("aria-label", label);
    for (const choice of choices) {
      const option = el("option", "", choice);
      option.value = choice;
      select.append(option);
    }
    select.value = choices.includes(value) ? value : "空";
    return select;
  }

  function storyboardDuration(draft) {
    const raw = String(draft.planned_duration ?? "").trim();
    if (!raw) return null;
    const value = Number(raw);
    return Number.isInteger(value) && value >= 1 && value <= 3600
      ? value
      : null;
  }

  function storyboardStatusFor(draft) {
    return String(draft.description ?? "").trim() &&
      storyboardDuration(draft) !== null
      ? "complete"
      : "missing";
  }

  function storyboardFilterActive() {
    return Boolean(storyboardFilterValue.trim()) ||
      storyboardStatusValue !== "all";
  }

  function storyboardMatches(shot, draft) {
    if (
      storyboardStatusValue !== "all" &&
      storyboardStatusFor(draft) !== storyboardStatusValue
    ) {
      return false;
    }
    const query = storyboardFilterValue.trim().toLowerCase();
    if (!query) return true;
    return [
      shotNumber(shot),
      shot.title,
      draft.description,
      draft.characters,
      draft.scene,
      draft.narration,
      draft.audio_bgm,
      draft.notes,
    ].some((value) => storyboardText(value).toLowerCase().includes(query));
  }

  function storyboardControl(draft, key) {
    const names = {
      description: "descriptionInput",
      characters: "charactersInput",
      scene: "sceneInput",
      shot_size: "sizeSelect",
      camera_move: "moveSelect",
      planned_duration: "durationInput",
      narration: "narrationInput",
      audio_bgm: "audioInput",
      notes: "notesInput",
    };
    return names[key] ? draft[names[key]] : null;
  }

  function storyboardDirtyPatch(shot, draft) {
    const saved = storyboardFields(shot);
    const fields = {};
    for (const key of storyboardEditableFields) {
      if (String(draft[key] ?? "") === String(saved[key] ?? "")) continue;
      if (key === "planned_duration") {
        const raw = String(draft[key] ?? "").trim();
        if (raw === "") {
          fields[key] = null;
          continue;
        }
        const value = Number(raw);
        if (!Number.isInteger(value) || value < 1 || value > 3600) continue;
        fields[key] = value;
      } else if (key === "shot_size" || key === "camera_move") {
        fields[key] = draft[key] || "空";
      } else {
        fields[key] = String(draft[key] ?? "");
      }
    }
    return fields;
  }

  function updateStoryboardTotal() {
    if (!els.storyboardTotal) return;
    let total = 0;
    let complete = 0;
    for (const shot of state.shots) {
      const draft = state.storyboardDrafts.get(shot.id) || storyboardDraftFor(shot);
      const duration = storyboardDuration(draft);
      if (duration !== null) total += duration;
      if (storyboardStatusFor(draft) === "complete") complete += 1;
    }
    const values = {
      shots: state.shots.length,
      planned: Math.round(total * 100) / 100,
      missing: state.shots.length - complete,
    };
    const nodes = els.storyboardTotal.querySelectorAll("[data-storyboard-total]");
    for (const node of nodes) {
      const value = values[node.dataset.storyboardTotal];
      if (value === undefined) continue;
      node.textContent = String(value);
    }
  }

  function updateStoryboardHighlight() {
    if (!els.storyboardBody) return;
    for (const row of els.storyboardBody.querySelectorAll(".storyboard-row")) {
      row.dataset.active = String(row.dataset.shotId === state.activeShotId);
    }
  }

  function applyStoryboardColumns() {
    if (!els.storyboardTable) return;
    for (const cell of els.storyboardTable.querySelectorAll("[data-storyboard-column]")) {
      const key = cell.dataset.storyboardColumn;
      if (!storyboardColumnKeys.includes(key)) continue;
      cell.hidden = storyboardHiddenColumns.has(key);
    }
  }

  function applyStoryboardSaved(shotId, sent, saved, previous) {
    const shot = state.shots.find((item) => item.id === shotId);
    const fields = storyboardFields(saved);
    if (shot) {
      for (const key of storyboardEditableFields) shot[key] = fields[key];
    }
    if (state.activeShot && state.activeShot.id === shotId) {
      for (const key of storyboardEditableFields) {
        state.activeShot[key] = fields[key];
      }
      setDescriptionField(fields.description);
      renderWorkspaceContext();
    }
    const draft = state.storyboardDrafts.get(shotId);
    if (draft) {
      const baseline = previous || sent;
      for (const key of storyboardEditableFields) {
        if (!(key in sent)) continue;
        if (
          storyboardFieldValue(draft, key) !==
          storyboardFieldValue(baseline, key)
        ) {
          continue;
        }
        draft[key] = fields[key];
        const control = storyboardControl(draft, key);
        if (control && control !== document.activeElement) {
          control.value = fields[key];
        }
      }
      if (shot) updateStoryboardDirty(shot, draft);
      if (draft.row) draft.row.dataset.status = storyboardStatusFor(draft);
    }
    updateStoryboardTotal();
  }

  async function saveStoryboardRow(shotId, fields) {
    const shot = state.shots.find((item) => item.id === shotId);
    const draft = state.storyboardDrafts.get(shotId);
    if (!shot || !draft) return;
    const patch = fields || storyboardDirtyPatch(shot, draft);
    if (!patch || Object.keys(patch).length === 0) {
      updateStoryboardDirty(shot, draft);
      return;
    }
    if (draft.saving) {
      Object.assign(draft.pending, patch);
      return draft.savePromise;
    }
    setStoryboardSaving(draft, true);
    draft.savePromise = (async () => {
      try {
        const saved = await api("/api/storyboard/patch", {
          method: "POST",
          body: {
            episode: state.activeEpisode || "EP01",
            shot_id: shotId,
            fields: patch,
          },
        });
        applyStoryboardSaved(shotId, patch, saved);
      } catch (error) {
        draft.pending = {};
        setNotice(
          error instanceof Error ? error.message : String(error),
          "error"
        );
      } finally {
        setStoryboardSaving(draft, false);
        const pending = draft.pending;
        draft.pending = {};
        if (pending && Object.keys(pending).length > 0) {
          await saveStoryboardRow(shotId, pending);
        }
      }
    })();
    return draft.savePromise;
  }

  async function patchStoryboardFields(shotId, fields, context) {
    const id = String(shotId || "");
    const patch = {};
    for (const key of storyboardEditableFields) {
      if (fields && Object.prototype.hasOwnProperty.call(fields, key)) {
        patch[key] = fields[key];
      }
    }
    if (!id || Object.keys(patch).length === 0) return null;
    const captured = context && typeof context === "object" ? context : {};
    const project =
      captured.project !== undefined
        ? String(captured.project || "")
        : currentProjectKey();
    const episode =
      captured.episode !== undefined
        ? String(captured.episode || "")
        : state.activeEpisode || "";
    if (
      (captured.project !== undefined && project !== currentProjectKey()) ||
      (captured.episode !== undefined &&
        episode !== (state.activeEpisode || ""))
    ) {
      throw new Error("项目或分集已变化，分镜字段未保存");
    }
    const previous = (() => {
      const shot = state.shots.find((item) => item.id === id);
      return shot ? storyboardFields(shot) : null;
    })();
    const saved = await api("/api/storyboard/patch", {
      method: "POST",
      body: {
        episode: episode || "EP01",
        shot_id: id,
        fields: patch,
      },
    });
    if (
      project === currentProjectKey() &&
      episode === (state.activeEpisode || "")
    ) {
      applyStoryboardSaved(id, patch, saved, previous);
    }
    return saved;
  }

  function scheduleStoryboardSave(shotId) {
    const draft = state.storyboardDrafts.get(shotId);
    if (!draft) return;
    if (draft.timer) window.clearTimeout(draft.timer);
    draft.timer = window.setTimeout(() => {
      draft.timer = null;
      run(() => saveStoryboardRow(shotId));
    }, storyboardSaveDelay);
  }

  function flushStoryboardSave(shotId) {
    const draft = state.storyboardDrafts.get(shotId);
    if (!draft) return;
    if (draft.timer) {
      window.clearTimeout(draft.timer);
      draft.timer = null;
    }
    if (draft.flushTimer) return;
    draft.flushTimer = window.setTimeout(() => {
      draft.flushTimer = null;
      run(() => saveStoryboardRow(shotId));
    }, 0);
  }

  async function flushWorkbenchEdits() {
    const failures = [];
    await flushImageWorkspace();
    for (const [shotId, draft] of state.storyboardDrafts) {
      if (!draft) continue;
      if (draft.timer) {
        window.clearTimeout(draft.timer);
        draft.timer = null;
      }
      if (draft.flushTimer) {
        window.clearTimeout(draft.flushTimer);
        draft.flushTimer = null;
      }
      const shot = state.shots.find((item) => item.id === shotId);
      if (!shot) continue;
      updateStoryboardDirty(shot, draft);
      if (
        !draft.dirty &&
        !draft.saving &&
        Object.keys(draft.pending || {}).length === 0
      ) {
        continue;
      }
      try {
        await saveStoryboardRow(shotId);
      } catch (error) {
        failures.push(
          `镜头 ${shotNumber(shot)}：${
            error instanceof Error ? error.message : String(error)
          }`
        );
      }
      if (draft.dirty) {
        failures.push(`镜头 ${shotNumber(shot)} 仍有未保存修改`);
      }
    }
    await flushEpisodeScript();
    if (state.scriptDirty) failures.push("剧本仍有未保存修改");
    if (failures.length > 0) {
      throw new Error(`保存失败，未切换：${failures[0]}`);
    }
  }

  function focusStoryboardControl(row, field) {
    if (!els.storyboardBody || !row) return;
    const rows = Array.from(
      els.storyboardBody.querySelectorAll(".storyboard-row")
    ).filter((item) => !item.hidden);
    const next = rows[rows.indexOf(row) + 1];
    if (!next) return;
    const control = Array.from(
      next.querySelectorAll("[data-storyboard-field]")
    ).find((item) => item.dataset.storyboardField === field);
    if (control && !control.closest("td").hidden) control.focus();
  }

  function findStoryboardRow(shotId) {
    if (!els.storyboardBody || !shotId) return null;
    for (const row of els.storyboardBody.querySelectorAll(".storyboard-row")) {
      if (row.dataset.shotId === shotId) return row;
    }
    return null;
  }

  function focusStoryboardDescription(shotId) {
    if (!els.storyboardBody || !shotId) return false;
    let row = findStoryboardRow(shotId);
    if (!row && storyboardFilterActive()) {
      storyboardFilterValue = "";
      storyboardStatusValue = "all";
      if (els.storyboardFilter) els.storyboardFilter.value = "";
      if (els.storyboardStatusFilter) els.storyboardStatusFilter.value = "all";
      renderStoryboard();
      row = findStoryboardRow(shotId);
    }
    if (!row) return false;
    const control = row.querySelector(
      '[data-storyboard-field="description"]'
    );
    if (!control || control.closest("td").hidden) return false;
    control.focus();
    if (typeof control.scrollIntoView === "function") {
      control.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    return true;
  }

  async function reorderStoryboardShots(sourceId, targetId) {
    if (storyboardFilterActive()) {
      setNotice("筛选时不能拖动排序。", "copper");
      return;
    }
    const ids = state.shots.map((item) => item.id);
    const from = ids.indexOf(sourceId);
    const to = ids.indexOf(targetId);
    if (from < 0 || to < 0 || from === to) return;
    ids.splice(to, 0, ids.splice(from, 1)[0]);
    await api("/api/storyboard/reorder", {
      method: "POST",
      body: {
        episode: state.activeEpisode || "EP01",
        shot_ids: ids,
      },
    });
    await loadShots();
    setNotice("分镜顺序已更新。", "ok");
  }

  async function insertStoryboardShot(shotId, options = {}) {
    const above = Boolean(options.above) && Boolean(shotId);
    const focusDescription = Boolean(options.focusDescription);
    if (state.trackedBusy) {
      setNotice("上一项镜头操作尚未完成。", "copper");
      return;
    }
    state.trackedBusy = true;
    syncTrackedControls();
    try {
      const shot = await api("/api/shots", {
        method: "POST",
        body: shotId ? { after_shot_id: shotId } : {},
      });
      let reorderError = null;
      if (shot && shot.id) {
        rememberHistory({
          kind: "create",
          shotId: shot.id,
          label: shotLabel(shot),
        });
        if (shotId) {
          const ids = state.shots.map((item) => item.id);
          const targetIndex = ids.indexOf(shotId);
          if (targetIndex < 0) {
            reorderError = new Error("目标镜头不在当前分集");
          } else {
            ids.splice(targetIndex + (above ? 0 : 1), 0, shot.id);
            try {
              await api("/api/storyboard/reorder", {
                method: "POST",
                body: {
                  episode: state.activeEpisode || "EP01",
                  shot_ids: ids,
                },
              });
            } catch (error) {
              reorderError = error;
            }
          }
        }
      }
      await loadShots();
      if (shot && shot.id) await selectShot(shot.id);
      if (focusDescription && shot && shot.id) {
        focusStoryboardDescription(shot.id);
      }
      if (reorderError) {
        const message =
          reorderError instanceof Error
            ? reorderError.message
            : String(reorderError);
        setNotice(
          `镜头已插入，但${above ? "上移" : "下移"}失败：${message}；可拖动排序。`,
          "error"
        );
      } else {
        setNotice(above ? "已在上方插入新镜头。" : "已在下方插入新镜头。", "ok");
      }
    } finally {
      state.trackedBusy = false;
      syncTrackedControls();
    }
  }

  async function copyStoryboardShot(shotId) {
    if (state.trackedBusy) {
      setNotice("上一项镜头操作尚未完成。", "copper");
      return;
    }
    state.trackedBusy = true;
    syncTrackedControls();
    try {
      const shot = await api("/api/storyboard/copy", {
        method: "POST",
        body: {
          episode: state.activeEpisode || "EP01",
          shot_id: shotId,
        },
      });
      if (shot && shot.id) {
        rememberHistory({
          kind: "create",
          shotId: shot.id,
          label: shotLabel(shot),
        });
      }
      await loadShots();
      if (shot && shot.id) await selectShot(shot.id);
      setNotice("已复制镜头。", "ok");
    } finally {
      state.trackedBusy = false;
      syncTrackedControls();
    }
  }

  async function deleteStoryboardShot(shotId, options = {}) {
    const shot = state.shots.find((item) => item.id === shotId);
    if (!shot) return;
    if (state.trackedBusy) {
      setNotice("上一项镜头操作尚未完成。", "copper");
      return;
    }
    const label = shotLabel(shot);
    if (options.confirmed !== true) {
      const confirmed = window.confirm(
        `确认删除镜头 ${label}？原始素材会保留，可在当前页面用 Ctrl+Z 恢复。`
      );
      if (!confirmed) return;
    }
    const neighbor = neighborShotId(shot.id);
    state.trackedBusy = true;
    syncTrackedControls();
    try {
      await applyShotVisibility(shot.id, true);
      rememberHistory({ kind: "delete", shotId: shot.id, label });
      await loadShots();
      if (neighbor && state.activeShotId !== neighbor) await selectShot(neighbor);
      setNotice(`已删除镜头 ${label}；可用撤销恢复。`, "ok");
    } finally {
      state.trackedBusy = false;
      syncTrackedControls();
    }
  }

  function storyboardFieldBlank(key, value) {
    const text = storyboardText(value).trim();
    if (key === "shot_size" || key === "camera_move") {
      return !text || text === "空";
    }
    return !text;
  }

  function storyboardDraftIsBlank(shotId) {
    const draft = state.storyboardDrafts.get(shotId);
    if (!draft) return true;
    return storyboardEditableFields.every((key) =>
      storyboardFieldBlank(key, draft[key])
    );
  }

  function storyboardDetailIsEmpty(detail) {
    if (!detail) return false;
    if (storyboardTitleText(detail)) return false;
    for (const key of storyboardEditableFields) {
      if (!storyboardFieldBlank(key, detail[key])) return false;
    }
    if (!Array.isArray(detail.takes)) return false;
    for (const take of detail.takes) {
      if (!take || typeof take !== "object") return false;
      if (String(take.prompt ?? "").trim()) return false;
      if (!Array.isArray(take.references)) return false;
      if (take.references.length > 0) return false;
      if (take.video_asset_id || take.video) return false;
      if (take.snapshot) return false;
      if (String(take.model ?? "").trim()) return false;
      if (take.duration !== null && take.duration !== undefined) return false;
      if (String(take.batch ?? "").trim()) return false;
    }
    return true;
  }

  async function moveStoryboardShot(shotId, direction) {
    if (!shotId || !Number.isInteger(direction) || direction === 0) return;
    if (state.trackedBusy) {
      setNotice("上一项镜头操作尚未完成。", "copper");
      return;
    }
    const ids = state.shots.map((item) => item.id);
    const from = ids.indexOf(shotId);
    if (from < 0) return;
    const to = from + direction;
    if (to < 0 || to >= ids.length) {
      setNotice("镜头已在分镜边界。", "copper");
      return;
    }
    const shot = state.shots[from];
    state.trackedBusy = true;
    syncTrackedControls();
    try {
      ids.splice(to, 0, ids.splice(from, 1)[0]);
      await api("/api/storyboard/reorder", {
        method: "POST",
        body: {
          episode: state.activeEpisode || "EP01",
          shot_ids: ids,
        },
      });
      await loadShots();
      setNotice(
        `已${direction < 0 ? "上移" : "下移"}镜头 ${shotNumber(shot)}。`,
        "ok"
      );
    } finally {
      state.trackedBusy = false;
      syncTrackedControls();
    }
  }

  async function deleteEmptyStoryboardShot(shotId) {
    const shot = state.shots.find((item) => item.id === shotId);
    if (!shot) return;
    if (state.trackedBusy) {
      setNotice("上一项镜头操作尚未完成。", "copper");
      return;
    }
    state.trackedBusy = true;
    syncTrackedControls();
    try {
      let detail = null;
      let archive = null;
      try {
        [detail, archive] = await Promise.all([
          api(`/api/shots/${encodeURIComponent(shotId)}`),
          api(`/api/archive?shot_id=${encodeURIComponent(shotId)}`),
        ]);
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        setNotice(`无法确认镜头内容，未删除：${message}`, "error");
        return;
      }
      if (!Array.isArray(archive)) {
        setNotice("无法确认镜头归档，未删除。", "error");
        return;
      }
      const detailVerified =
        detail &&
        typeof detail === "object" &&
        !Array.isArray(detail) &&
        Array.isArray(detail.takes) &&
        detail.takes.every(
          (take) =>
            take &&
            typeof take === "object" &&
            Array.isArray(take.references)
        );
      if (!detailVerified) {
        setNotice("无法确认镜头内容，未删除。", "error");
        return;
      }
      const blank =
        archive.length === 0 &&
        storyboardDetailIsEmpty(detail) &&
        storyboardDraftIsBlank(shotId);
      if (!blank) {
        const confirmed = window.confirm(
          `镜头 ${shotNumber(shot)} 含内容或归档素材，确认删除？原始素材会保留，可用 Ctrl+Z 恢复。`
        );
        if (!confirmed) return;
      }
      const neighbor = neighborShotId(shot.id);
      await applyShotVisibility(shot.id, true);
      rememberHistory({
        kind: "delete",
        shotId: shot.id,
        label: shotLabel(shot),
      });
      await loadShots();
      if (neighbor && state.activeShotId !== neighbor) await selectShot(neighbor);
      setNotice(`已删除镜头 ${shotNumber(shot)}；可用撤销恢复。`, "ok");
    } finally {
      state.trackedBusy = false;
      syncTrackedControls();
    }
  }

  function renderStoryboard() {
    if (!els.storyboardBody) return;
    clear(els.storyboardBody);
    const filtered = storyboardFilterActive();
    let rendered = 0;
    for (const shot of state.shots) {
      const draft = storyboardDraftFor(shot);
      if (!storyboardMatches(shot, draft)) continue;
      rendered += 1;
      const row = el("tr", "storyboard-row");
      row.dataset.shotId = shot.id;
      row.dataset.active = String(shot.id === state.activeShotId);
      row.dataset.dirty = String(draft.dirty);
      row.dataset.status = storyboardStatusFor(draft);

      const makeCell = (key) => {
        const cell = el("td", `storyboard-col-${key}`);
        cell.dataset.storyboardColumn = key;
        return cell;
      };

      const handleCell = makeCell("handle");
      const handle = el("span", "storyboard-handle", "⋮⋮");
      handle.draggable = !filtered;
      handle.setAttribute("aria-disabled", String(filtered));
      handle.title = filtered ? "筛选时不能拖动排序" : "拖动排序";
      handle.addEventListener("dragstart", (event) => {
        if (storyboardFilterActive()) {
          event.preventDefault();
          return;
        }
        storyboardDragId = shot.id;
        row.dataset.dragging = "true";
        if (event.dataTransfer) {
          event.dataTransfer.effectAllowed = "move";
          event.dataTransfer.setData("text/plain", shot.id);
        }
      });
      handle.addEventListener("dragend", () => {
        storyboardDragId = null;
        row.dataset.dragging = "false";
        for (const item of els.storyboardBody.querySelectorAll(".storyboard-row")) {
          item.dataset.drop = "false";
        }
      });
      handleCell.append(handle);

      const numberCell = makeCell("number");
      const selectButton = el("button", "storyboard-select", shotNumber(shot));
      selectButton.type = "button";
      selectButton.title = `选择镜头 ${shotNumber(shot)}`;
      selectButton.addEventListener("click", () => run(() => selectShot(shot.id)));
      const titleText = storyboardTitleText(shot);
      numberCell.append(selectButton);
      if (titleText) {
        numberCell.append(el("span", "storyboard-title", titleText));
      }
      numberCell.append(
        el(
          "span",
          "storyboard-status",
          storyboardStatusFor(draft) === "complete" ? "已完整" : "待补"
        )
      );

      const thumbnailCell = makeCell("thumbnail");
      const thumb = el("button", "storyboard-thumb");
      thumb.type = "button";
      thumb.setAttribute(
        "aria-label",
        `选择镜头 ${shotNumber(shot)} 并进入生图`
      );
      thumb.title = "选择镜头并进入生图";
      if (shot.thumbnail_url) {
        const image = el("img");
        image.src = shot.thumbnail_url;
        image.alt = "";
        image.loading = "lazy";
        thumb.append(image);
      } else {
        thumb.append(el("span", "", "无图"));
      }
      thumb.addEventListener("click", () => {
        run(async () => {
          await flushWorkbenchEdits();
          await selectShot(shot.id);
          imageIntendedMode = "shot";
          setWorkspace("image");
        });
      });
      thumbnailCell.append(thumb);

      const descriptionCell = makeCell("description");
      const description = el("textarea");
      description.rows = 2;
      description.maxLength = 10000;
      description.spellcheck = false;
      description.value = draft.description;
      description.setAttribute(
        "aria-label",
        `镜头 ${shotNumber(shot)} 分镜描述`
      );
      descriptionCell.append(description);

      const textInput = (key, label) => {
        const input = el("input");
        input.type = "text";
        input.maxLength = 10000;
        input.spellcheck = false;
        input.value = draft[key];
        input.placeholder = "—";
        input.setAttribute(
          "aria-label",
          `镜头 ${shotNumber(shot)} ${label}`
        );
        return input;
      };

      const charactersCell = makeCell("characters");
      const characters = textInput("characters", "角色");
      charactersCell.append(characters);

      const sceneCell = makeCell("scene");
      const scene = textInput("scene", "场景");
      sceneCell.append(scene);

      const sizeCell = makeCell("shot_size");
      const size = storyboardChoice(
        SHOT_SIZE_CHOICES,
        draft.shot_size,
        `镜头 ${shotNumber(shot)} 景别`
      );
      sizeCell.append(size);

      const moveCell = makeCell("camera_move");
      const move = storyboardChoice(
        CAMERA_MOVE_CHOICES,
        draft.camera_move,
        `镜头 ${shotNumber(shot)} 运镜`
      );
      moveCell.append(move);

      const durationCell = makeCell("planned_duration");
      const duration = el("input");
      duration.type = "number";
      duration.min = "1";
      duration.max = "3600";
      duration.step = "1";
      duration.value = draft.planned_duration;
      duration.placeholder = "未填";
      duration.setAttribute(
        "aria-label",
        `镜头 ${shotNumber(shot)} 计划时长，单位秒`
      );
      durationCell.append(duration);
      duration.addEventListener(
        "wheel",
        (event) => {
          if (event.ctrlKey || event.metaKey) return;
          if (!event.deltaY) return;
          event.preventDefault();
          const raw = duration.value.trim();
          const current = raw === "" ? 0 : Number(raw);
          const base = Number.isFinite(current) ? Math.trunc(current) : 0;
          const next = Math.min(
            3600,
            Math.max(1, base + (event.deltaY < 0 ? 1 : -1))
          );
          if (duration.value === String(next)) return;
          duration.value = String(next);
          duration.dispatchEvent(new Event("input", { bubbles: true }));
        },
        { passive: false }
      );

      const narrationCell = makeCell("narration");
      const narration = textInput("narration", "旁白");
      narrationCell.append(narration);

      const audioCell = makeCell("audio_bgm");
      const audio = textInput("audio_bgm", "音乐");
      audioCell.append(audio);

      const notesCell = makeCell("notes");
      const notes = el("textarea");
      notes.rows = 2;
      notes.maxLength = 10000;
      notes.spellcheck = false;
      notes.value = draft.notes;
      notes.setAttribute("aria-label", `镜头 ${shotNumber(shot)} 备注`);
      notesCell.append(notes);

      const actionCell = makeCell("actions");
      const actions = el("div", "storyboard-actions");
      const insertButton = el("button", "quiet", "插入");
      insertButton.type = "button";
      insertButton.title =
        `在镜头 ${shotNumber(shot)} 后插入（Alt+S）；` +
        "在上方插入（Alt+Shift+S）";
      insertButton.setAttribute("aria-keyshortcuts", "Alt+S Alt+Shift+S");
      insertButton.addEventListener("click", () =>
        run(() => insertStoryboardShot(shot.id))
      );
      const copyButton = el("button", "quiet", "复制");
      copyButton.type = "button";
      copyButton.title = `复制镜头 ${shotNumber(shot)}（Alt+D）`;
      copyButton.setAttribute("aria-keyshortcuts", "Alt+D");
      copyButton.addEventListener("click", () =>
        run(() => copyStoryboardShot(shot.id))
      );
      const deleteButton = el("button", "quiet", "删除");
      deleteButton.type = "button";
      deleteButton.title =
        `删除镜头 ${shotNumber(shot)}（Alt+Backspace / Alt+Delete 仅限空镜头）`;
      deleteButton.setAttribute(
        "aria-keyshortcuts",
        "Alt+Backspace Alt+Delete"
      );
      deleteButton.addEventListener("click", () =>
        run(() => deleteStoryboardShot(shot.id))
      );
      actions.append(insertButton, copyButton, deleteButton);
      actionCell.append(actions);

      row.addEventListener("dragover", (event) => {
        if (
          !storyboardDragId ||
          storyboardDragId === shot.id ||
          storyboardFilterActive()
        ) {
          return;
        }
        event.preventDefault();
        row.dataset.drop = "true";
        if (event.dataTransfer) event.dataTransfer.dropEffect = "move";
      });
      row.addEventListener("dragleave", () => {
        row.dataset.drop = "false";
      });
      row.addEventListener("drop", (event) => {
        if (!storyboardDragId || storyboardFilterActive()) return;
        event.preventDefault();
        row.dataset.drop = "false";
        const sourceId = storyboardDragId;
        storyboardDragId = null;
        if (sourceId === shot.id) return;
        run(() => reorderStoryboardShots(sourceId, shot.id));
      });

      const controls = [
        description,
        characters,
        scene,
        size,
        move,
        duration,
        narration,
        audio,
        notes,
      ];
      const fields = [
        "description",
        "characters",
        "scene",
        "shot_size",
        "camera_move",
        "planned_duration",
        "narration",
        "audio_bgm",
        "notes",
      ];
      const onEdit = () => {
        draft.description = description.value;
        draft.characters = characters.value;
        draft.scene = scene.value;
        draft.shot_size = size.value || "空";
        draft.camera_move = move.value || "空";
        draft.planned_duration = duration.value;
        draft.narration = narration.value;
        draft.audio_bgm = audio.value;
        draft.notes = notes.value;
        updateStoryboardDirty(shot, draft);
        updateStoryboardTotal();
      };
      controls.forEach((control, index) => {
        control.dataset.storyboardField = fields[index];
        control.addEventListener("input", () => {
          onEdit();
          scheduleStoryboardSave(shot.id);
        });
        control.addEventListener("change", () => {
          onEdit();
          flushStoryboardSave(shot.id);
        });
        control.addEventListener("blur", () => {
          flushStoryboardSave(shot.id);
        });
      });

      draft.row = row;
      draft.handle = handle;
      draft.descriptionInput = description;
      draft.charactersInput = characters;
      draft.sceneInput = scene;
      draft.sizeSelect = size;
      draft.moveSelect = move;
      draft.durationInput = duration;
      draft.narrationInput = narration;
      draft.audioInput = audio;
      draft.notesInput = notes;

      row.append(
        handleCell,
        numberCell,
        thumbnailCell,
        descriptionCell,
        charactersCell,
        sceneCell,
        sizeCell,
        moveCell,
        durationCell,
        narrationCell,
        audioCell,
        notesCell,
        actionCell
      );
      els.storyboardBody.append(row);
    }
    els.storyboardEmpty.hidden = rendered > 0;
    els.storyboardEmpty.textContent = state.shots.length === 0
      ? "无镜头。"
      : "没有符合筛选条件的镜头。";
    applyStoryboardColumns();
    updateStoryboardTotal();
  }

  function renderStoryboardPrint() {
    if (!els.storyboardPrintBody) return;
    clear(els.storyboardPrintBody);
    let total = 0;
    for (const shot of state.shots) {
      const draft = storyboardDraftFor(shot);
      const duration = storyboardDuration(draft);
      if (duration !== null) total += duration;
      const cell = (value) => {
        const node = el("td");
        node.textContent = storyboardText(value);
        return node;
      };
      const thumbCell = el("td");
      if (shot.thumbnail_url) {
        const image = el("img");
        image.src = shot.thumbnail_url;
        image.alt = "";
        image.loading = "lazy";
        thumbCell.append(image);
      } else {
        thumbCell.textContent = "—";
      }
      const row = el("tr");
      row.append(
        cell(shotNumber(shot)),
        thumbCell,
        cell(draft.description),
        cell(draft.characters),
        cell(draft.scene),
        cell(draft.shot_size),
        cell(draft.camera_move),
        cell(draft.planned_duration),
        cell(draft.narration),
        cell(draft.audio_bgm),
        cell(draft.notes)
      );
      els.storyboardPrintBody.append(row);
    }
    if (els.storyboardPrintMeta) {
      const episode = state.activeEpisode || "未载入";
      const rounded = Math.round(total * 100) / 100;
      els.storyboardPrintMeta.textContent =
        `分集 ${episode} · ${state.shots.length} 镜 · 计划 ${rounded} 秒`;
    }
  }

  function openStoryboardPrint() {
    if (!els.storyboardPrintView) return;
    renderStoryboardPrint();
    els.storyboardPrintView.hidden = false;
    if (els.printStoryboardRun) els.printStoryboardRun.focus();
  }

  let storyboardPrintTitleBefore = "";
  let storyboardPrintTitleActive = false;
  let storyboardPrintBusy = false;

  function sanitizePrintTitle(value) {
    const text = String(value === null || value === undefined ? "" : value)
      .replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_")
      .replace(/\s+/g, " ")
      .trim();
    return text || "未命名";
  }

  function storyboardPrintTitle() {
    const project = state.session && state.session.project
      ? state.session.project
      : "未命名项目";
    const episode = state.activeEpisode || "未载入";
    return `${sanitizePrintTitle(project)}_${sanitizePrintTitle(episode)}_分镜表`;
  }

  function restoreStoryboardPrintTitle() {
    if (!storyboardPrintTitleActive) return;
    storyboardPrintTitleActive = false;
    const previousTitle = storyboardPrintTitleBefore;
    storyboardPrintTitleBefore = "";
    document.title = previousTitle;
  }

  function waitForPrintImages() {
    const images = els.storyboardPrintBody
      ? Array.from(els.storyboardPrintBody.querySelectorAll("img"))
      : [];
    return Promise.all(
      images.map(
        (image) =>
          new Promise((resolve) => {
            if (image.complete) {
              resolve();
              return;
            }
            let settled = false;
            const finish = () => {
              if (settled) return;
              settled = true;
              image.removeEventListener("load", finish);
              image.removeEventListener("error", finish);
              resolve();
            };
            image.addEventListener("load", finish, { once: true });
            image.addEventListener("error", finish, { once: true });
            window.setTimeout(finish, 3000);
          })
      )
    );
  }

  async function exportStoryboardPdf() {
    if (storyboardPrintBusy) return;
    if (!els.storyboardPrintView || els.storyboardPrintView.hidden) return;
    storyboardPrintBusy = true;
    try {
      renderStoryboardPrint();
      await waitForPrintImages();
      if (!els.storyboardPrintView || els.storyboardPrintView.hidden) return;
      if (!storyboardPrintTitleActive) {
        storyboardPrintTitleBefore = document.title;
        storyboardPrintTitleActive = true;
      }
      document.title = storyboardPrintTitle();
      window.print();
    } finally {
      storyboardPrintBusy = false;
      restoreStoryboardPrintTitle();
    }
  }

  function closeStoryboardPrint() {
    if (!els.storyboardPrintView) return;
    els.storyboardPrintView.hidden = true;
    restoreStoryboardPrintTitle();
  }

  async function selectShot(shotId) {
    const detail = await api(`/api/shots/${encodeURIComponent(shotId)}`);
    if (els.archiveDialog && els.archiveDialog.open && !state.archiveBusy) {
      els.archiveDialog.close();
    }
    state.activeShot = detail;
    state.activeShotId = detail.id;
    state.shotPage = Math.max(0, Math.floor(state.shots.findIndex((shot) => shot.id === detail.id) / pageSize.shot));
    renderShotList();
    renderShotDescription(detail);
    closeCompare();
    els.requestText.value = "";
    const take = pickDefaultTake(detail);
    showTake(take ? take.id : null);
  }

  function pickDefaultTake(shot) {
    if (!shot || !Array.isArray(shot.takes) || shot.takes.length === 0) {
      return null;
    }
    const takes = shot.takes;
    if (shot.edit_take_id) {
      const chosen = takes.find((take) => take.id === shot.edit_take_id);
      if (chosen) return chosen;
    }
    for (let index = takes.length - 1; index >= 0; index -= 1) {
      if (takes[index].status === "attached") return takes[index];
    }
    for (let index = takes.length - 1; index >= 0; index -= 1) {
      if (takes[index].status === "draft") return takes[index];
    }
    return takes[takes.length - 1];
  }

  function resetStage() {
    els.activeKicker.textContent = "未选择镜头";
    els.activeTitle.textContent = "从左侧选择镜头";
    els.takeBadge.textContent = "等待载入";
    els.takeBadge.dataset.status = "empty";
    els.takeVideo.pause();
    els.takeVideo.removeAttribute("src");
    els.takeVideo.hidden = true;
    els.takeVideo.load();
    els.playerEmpty.hidden = false;
    els.playerEmpty.querySelector("p").textContent = "画面未就绪";
    els.playerEmpty.querySelector("small").textContent =
      "选择镜头与版本后在此审看。预览不会改变编辑选择。";
    els.previewLabel.hidden = true;
    els.activeMeta.textContent = "等待本地会话。";
    clear(els.versionStrip);
    els.versionEmpty.hidden = true;
    els.versionHint.textContent = "点击版本仅预览；“设为编辑版本”才会改变选择。";
    els.draftFields.hidden = true;
    els.draftEmpty.hidden = false;
    els.draftEmpty.textContent = "尚未选择镜头。";
    els.draftPrompt.value = "";
    els.draftModel.value = "";
    els.draftDuration.value = "";
    els.draftBatch.value = "";
    state.draftRefs = [];
    renderDraftRefs();
    clear(els.referenceList);
    els.refCount.textContent = "0";
    els.refEmpty.hidden = false;
    els.promptEditor.value = "";
    els.promptEditor.readOnly = true;
    els.promptState.textContent = "未选择";
    els.addRef.disabled = true;
    els.savePrompt.disabled = true;
    els.forkBtn.disabled = true;
    els.copyShotDraft.disabled = true;
    els.copyEditorDraft.disabled = true;
    els.openAssetDialog.disabled = true;
    els.videoAttach.disabled = true;
    els.previewBtn.disabled = true;
    els.selectTake.disabled = true;
    els.reviewKeep.disabled = true;
    els.reviewRedo.disabled = true;
    els.compareToggle.disabled = true;
    state.previewTakeId = null;
    renderShotDescription(null);
    closeCompare();
    showContext();
    renderWorkspaceContext();
  }

  function showTake(takeId) {
    const shot = state.activeShot;
    if (!shot) {
      resetStage();
      return;
    }
    const take = findTake(shot, takeId);

    els.activeKicker.textContent = `镜头 ${shotNumber(shot)} · ${shot.takes.length} 个版本`;
    els.activeTitle.textContent = shot.title;

    if (!take) {
      state.previewTakeId = null;
      els.takeBadge.textContent = "无版本";
      els.takeBadge.dataset.status = "empty";
      els.takeVideo.pause();
      els.takeVideo.removeAttribute("src");
      els.takeVideo.hidden = true;
      els.takeVideo.load();
      els.playerEmpty.hidden = false;
      els.playerEmpty.querySelector("p").textContent = "该镜头还没有版本";
      els.playerEmpty.querySelector("small").textContent =
        "当前镜头没有可预览的版本，也无法从此处派生草稿。";
      els.previewLabel.hidden = true;
      els.activeMeta.textContent = "尚无版本。";
      clear(els.versionStrip);
      els.versionEmpty.hidden = false;
      els.draftFields.hidden = true;
      els.draftEmpty.hidden = false;
      els.draftEmpty.textContent = "该镜头没有草稿。";
      els.forkBtn.disabled = true;
      els.previewBtn.disabled = true;
      els.selectTake.disabled = true;
      els.videoAttach.disabled = true;
      els.reviewKeep.disabled = true;
      els.reviewRedo.disabled = true;
      els.compareToggle.disabled = true;
      els.promptEditor.value = "";
      els.promptEditor.readOnly = true;
      els.promptState.textContent = "未选择";
      els.addRef.disabled = true;
      els.savePrompt.disabled = true;
      clear(els.referenceList);
      els.refCount.textContent = "0";
      els.refEmpty.hidden = false;
      state.draftRefs = [];
      renderDraftRefs();
      showContext();
      renderWorkspaceContext();
      closeCompare();
      return;
    }

    state.previewTakeId = take.id;
    const editable = take.status === "draft";
    const videoAvailable = Boolean(
      take.video && take.video.available && take.video.asset_id
    );

    els.takeBadge.textContent = `V${take.version} · ${statusLabel(take.status)}`;
    els.takeBadge.dataset.status = take.status;
    els.previewLabel.hidden = false;
    els.previewLabel.textContent = `预览中 · V${take.version}`;

    if (videoAvailable) {
      const url = mediaUrl(take.video.asset_id);
      if (els.takeVideo.getAttribute("src") !== url) {
        els.takeVideo.pause();
        els.takeVideo.src = url;
      }
      els.takeVideo.hidden = false;
      els.playerEmpty.hidden = true;
    } else {
      els.takeVideo.pause();
      els.takeVideo.removeAttribute("src");
      els.takeVideo.hidden = true;
      els.takeVideo.load();
      els.playerEmpty.hidden = false;
      if (editable) {
        els.playerEmpty.querySelector("p").textContent = "空白草稿";
        els.playerEmpty.querySelector("small").textContent =
          "此草稿尚未附加视频。编辑输入后，可显式选择本地视频并确认附加。";
      } else if (take.video && !take.video.available) {
        els.playerEmpty.querySelector("p").textContent = "视频不可用";
        els.playerEmpty.querySelector("small").textContent =
          "已登记的本地视频缺失或不可访问，未自动替换。";
      } else {
        els.playerEmpty.querySelector("p").textContent = "此版本没有视频";
        els.playerEmpty.querySelector("small").textContent =
          "可查看输入与参考图，或新建草稿后再附加。";
      }
    }

    const review = take.review
      ? `${decisionLabel(take.review.decision)}${take.review.note ? ` · ${take.review.note}` : ""}`
      : "未审阅";
    const metaParts = [
      `V${take.version} · ${statusLabel(take.status)}`,
      `参考图 ${take.references.length} 张 · ${take.references_confirmed ? "已确认" : "未确认"}`,
      `审阅 ${review}`,
      videoAvailable ? "" : "无可用视频",
      take.id === shot.edit_take_id ? "当前编辑选择" : "",
    ].filter(Boolean);
    els.activeMeta.textContent = metaParts.join("　｜　");

    const isEdit = take.id === shot.edit_take_id;
    els.selectTake.disabled = isEdit;
    els.selectTake.textContent = isEdit ? "剪辑已选用" : "设为剪辑选用";
    els.previewBtn.disabled = false;
    els.reviewKeep.disabled = false;
    els.reviewRedo.disabled = false;
    els.compareToggle.disabled = shot.takes.length < 2;
    els.forkBtn.disabled = false;
    els.openAssetDialog.disabled = !editable;
    els.videoAttach.disabled = !editable;

    els.promptEditor.value = take.prompt || "";
    els.promptEditor.readOnly = !editable;
    els.promptState.textContent = editable ? "可编辑" : "已锁定";
    els.addRef.disabled = !editable;
    els.savePrompt.disabled = !editable;

    state.draftRefs = take.references.map((reference) => ({
      asset_id: reference.asset_id,
      role: reference.role || "参考",
    }));

    state.versionPage = Math.max(0, Math.floor(state.activeShot.takes.findIndex((item) => item.id === take.id) / pageSize.version));
    state.refPage = 0;
    renderInputs(take);
    renderVersionStrip(take);
    showContext();
    renderWorkspaceContext();
    if (!els.comparePanel.hidden) renderCompare();
  }

  function renderVersionStrip(take) {
    clear(els.versionStrip);
    const shot = state.activeShot;
    const versions = pageItems(shot ? shot.takes : [], "version");
    if (!versions.length) {
      els.versionEmpty.hidden = false;
      return;
    }
    els.versionEmpty.hidden = true;
    for (const version of versions) {
      const button = el("button", "version-chip");
      button.type = "button";
      button.dataset.status = version.status;
      button.dataset.preview = String(version.id === (take && take.id));
      button.dataset.edit = String(version.id === shot.edit_take_id);
      button.append(
        el("span", "v", `V${version.version}`),
        el(
          "span",
          "s",
          `${statusLabel(version.status)}${version.video && version.video.available ? " · 有片" : " · 无片"}`
        )
      );
      button.title = `预览 V${version.version}（不会改变编辑选择）`;
      button.addEventListener("click", () => run(() => showTake(version.id)));
      els.versionStrip.append(button);
    }
  }

  function renderReferencePage(take) {
    clear(els.referenceList);
    const references = take && Array.isArray(take.references) ? take.references : [];
    els.refCount.textContent = String(references.length);
    els.refEmpty.hidden = references.length > 0;

    pageItems(references, "ref").forEach((reference, index) => {
      const item = el("li", "reference-item");
      const openable = Boolean(reference.available && reference.asset_id);
      const thumb = openable
        ? el("button", "reference-thumb reference-thumb-button")
        : el("div", "reference-thumb");
      if (openable) {
        const image = el("img");
        image.src = mediaUrl(reference.asset_id);
        image.alt = `${reference.role || "参考"}：${reference.relative_path || ""}`;
        image.loading = "eager";
        thumb.type = "button";
        thumb.title = "放大查看参考原图";
        thumb.setAttribute(
          "aria-label",
          `放大查看参考图：${reference.role || "参考"} ${reference.relative_path || ""}`
        );
        thumb.append(image);
        thumb.addEventListener("click", () => openReferencePreview(reference));
      }
      thumb.append(el("span", "pos", pad(state.refPage * pageSize.ref + index + 1)));
      const role = reference.role || "参考";
      const displayRole = ["起始", "start"].includes(role) ? "首图" :
        ["目标", "target"].includes(role) ? "目标尾图" : role;
      const body = el("div", "reference-body");
      body.append(
        el("p", "reference-role", displayRole),
        el(
          "span",
          "reference-path",
          reference.relative_path || "未登记素材"
        )
      );
      if (!reference.available) {
        body.append(el("span", "reference-path reference-missing", "素材不可用"));
      }
      item.append(thumb, body);
      els.referenceList.append(item);
    });
  }

  function openReferencePreview(reference) {
    const role = reference.role || "参考";
    const path = reference.relative_path || "未登记素材";
    els.referencePreviewRole.textContent = role;
    els.referencePreviewPath.textContent = `${baseName(path)} · ${path}`;
    els.referencePreviewImage.src = mediaUrl(reference.asset_id);
    els.referencePreviewImage.alt = `${role}：${path}`;
    els.referencePreviewViewport.classList.remove("is-actual");
    els.referencePreviewZoom.setAttribute("aria-pressed", "false");
    els.referencePreviewZoom.textContent = "原始尺寸";
    els.referencePreviewViewport.scrollTop = 0;
    els.referencePreviewViewport.scrollLeft = 0;
    els.referencePreviewDialog.showModal();
  }

  function renderInputs(take) {
    renderReferencePage(take);
    const editable = Boolean(take && take.status === "draft");
    $("open-draft").disabled = !editable;
    els.copyShotDraft.disabled = !editable;
    els.copyEditorDraft.disabled = !editable;
    $("draft-state").textContent = editable ? "草稿" : take ? "已记录" : "—";
    $("prompt-preview").textContent = (take && take.prompt) || "没有提示词";
    if (!take) {
      els.draftEmpty.hidden = false;
      els.draftEmpty.textContent = "没有可编辑版本。";
      els.draftFields.hidden = true;
    } else if (editable) {
      els.draftEmpty.hidden = true;
      els.draftFields.hidden = false;
      els.draftPrompt.value = take.prompt || "";
      els.draftModel.value = take.model || "";
      els.draftDuration.value =
        take.duration === null || take.duration === undefined
          ? ""
          : String(take.duration);
      els.draftBatch.value = take.batch || "";
    } else {
      els.draftEmpty.hidden = false;
      els.draftEmpty.textContent =
        "当前预览是已锁定版本。新建草稿后可编辑提示词、参考图并附加视频。";
      els.draftFields.hidden = true;
    }
    renderDraftRefs();
    renderSelectedAssetNote();
  }

  function refMetadata(assetId) {
    const asset = findAsset(assetId);
    if (asset) {
      return {
        relative_path: asset.relative_path || assetPath(assetId),
        available: Boolean(asset.available),
      };
    }
    const take = currentTake();
    const reference =
      take && take.references.find((item) => item.asset_id === assetId);
    return {
      relative_path: reference ? reference.relative_path : "未登记素材",
      available: reference ? reference.available : false,
    };
  }

  function renderDraftRefs() {
    clear(els.draftRefs);
    const take = currentTake();
    const editable = Boolean(take && take.status === "draft");
    const refs = editable ? state.draftRefs : [];
    els.draftRefCount.textContent = String(refs.length);
    els.draftRefEmpty.hidden = refs.length > 0 || !editable;
    if (!editable) return;

    refs.forEach((reference, index) => {
      const info = refMetadata(reference.asset_id);
      const row = el("li", "draft-ref");
      if (info.available) {
        const image = el("img");
        image.src = mediaUrl(reference.asset_id);
        image.alt = info.relative_path || "参考图";
        image.loading = "lazy";
        row.append(image);
      } else {
        row.append(el("div", "asset-placeholder", "缺失"));
      }
      row.append(el("span", "path", info.relative_path || "未登记素材"));
      const role = el("input");
      role.type = "text";
      role.value = reference.role || "参考";
      role.setAttribute("aria-label", `参考图 ${index + 1} 角色`);
      role.addEventListener("input", () => {
        reference.role = role.value;
      });
      const remove = el("button", "quiet", "移除");
      remove.type = "button";
      remove.addEventListener("click", () => {
        state.draftRefs.splice(index, 1);
        renderDraftRefs();
        setNotice("已从本地草稿参考中移除；保存草稿后写入。", "copper");
      });
      row.append(role, remove);
      els.draftRefs.append(row);
    });
  }

  async function showInbox(data) {
    const items = data === undefined ? await api("/api/inbox") : data;
    state.inbox = Array.isArray(items) ? items : [];
    clear(els.inboxList);
    els.inboxCount.textContent = String(state.inbox.length);
    els.inboxEmpty.hidden = state.inbox.length > 0;

    for (const item of state.inbox) {
      const row = el("li", "inbox-item");
      row.append(el("span", "inbox-name", item.name || baseName(item.relative_path)));
      const meta = el("div", "inbox-meta");
      meta.append(
        el(
          "span",
          "",
          `${item.asset_type === "video" ? "视频" : "图片"} · ${formatSize(item.size)}`
        ),
        el("span", "", item.asset_id ? "已登记" : "未登记")
      );
      row.append(meta);
      const actions = el("div", "inbox-actions");

      if (!item.asset_id) {
        const register = el("button", "quiet", "登记素材");
        register.type = "button";
        register.addEventListener("click", () =>
          run(() => registerInbox(item))
        );
        actions.append(register);
      } else if (item.asset_type === "video") {
        const attach = el("button", "quiet", "附加视频…");
        attach.type = "button";
        attach.addEventListener("click", () =>
          run(() => attachLocal(item.asset_id))
        );
        actions.append(attach);
      } else {
        const add = el("button", "quiet", "加入草稿参考");
        add.type = "button";
        add.addEventListener("click", () =>
          run(() => addAssetReference(item))
        );
        actions.append(add);
      }
      row.append(actions);
      els.inboxList.append(row);
    }
  }

  async function registerInbox(item) {
    await api("/api/assets/register", {
      method: "POST",
      body: { relative_path: item.relative_path },
    });
    await Promise.all([loadAssets(), showInbox()]);
    setNotice(`已登记：${item.relative_path}`, "ok");
  }

  async function loadAssets() {
    const assets = await api("/api/assets");
    state.assets = Array.isArray(assets) ? assets : [];
    if (
      state.selectedAssetId &&
      !state.assets.some(
        (asset) =>
          asset.asset_id === state.selectedAssetId ||
          asset.id === state.selectedAssetId
      )
    ) {
      state.selectedAssetId = null;
    }
    renderAssets();
    renderSelectedAssetNote();
  }

  function renderAssets() {
    clear(els.assetList);
    els.assetEmpty.hidden = state.assets.length > 0;
    for (const asset of state.assets) {
      const assetId = asset.asset_id || asset.id;
      const card = el("button", "asset-card");
      card.type = "button";
      card.dataset.selected = String(assetId === state.selectedAssetId);
      if (asset.asset_type === "image" && asset.available) {
        const image = el("img");
        image.src = mediaUrl(assetId);
        image.alt = baseName(asset.relative_path);
        image.loading = "lazy";
        card.append(image);
      } else {
        card.append(
          el(
            "div",
            "asset-placeholder",
            asset.available ? (asset.asset_type === "video" ? "VIDEO" : "FILE") : "缺失"
          )
        );
      }
      card.append(
        el("span", "asset-name", baseName(asset.relative_path)),
        el(
          "span",
          "asset-type",
          `${asset.asset_type === "video" ? "视频" : "图片"}${asset.available ? "" : " · 不可用"}`
        )
      );
      card.title = asset.relative_path || "";
      card.addEventListener("click", () => {
        state.selectedAssetId = assetId;
        renderAssets();
        renderSelectedAssetNote();
      });
      card.addEventListener("dblclick", () => {
        if (asset.asset_type === "video") {
          run(() => attachLocal(assetId));
        } else {
          run(() => addAssetReference(asset));
        }
      });
      els.assetList.append(card);
    }
  }

  function renderSelectedAssetNote() {
    if (!state.selectedAssetId) {
      els.selectedAsset.textContent = "未选择素材。点击素材卡选择。";
      return;
    }
    const asset = findAsset(state.selectedAssetId);
    if (!asset) {
      els.selectedAsset.textContent = "未选择素材。点击素材卡选择。";
      return;
    }
    if (asset.asset_type === "video") {
      els.selectedAsset.textContent = `已选视频：${asset.relative_path}；请用“选择视频并附加”。`;
    } else {
      els.selectedAsset.textContent = `已选图片：${asset.relative_path}；可加入草稿参考。`;
    }
  }

  async function addSelectedAssetReference() {
    if (!state.selectedAssetId) {
      setNotice("请先在右侧素材库选择一张图片。", "copper");
      return;
    }
    const asset = findAsset(state.selectedAssetId);
    if (!asset) {
      setNotice("所选素材不在当前索引中。", "error");
      return;
    }
    await addAssetReference(asset);
  }

  async function addAssetReference(asset) {
    const take = currentTake();
    if (!take || take.status !== "draft") {
      setNotice("请先预览草稿版本，或新建草稿后再加入参考图。", "copper");
      return;
    }
    if (asset.asset_type !== "image") {
      setNotice("参考图只能选择图片；视频请走附加流程。", "error");
      return;
    }
    if (!asset.available) {
      setNotice("该素材当前不可用，不能加入参考。", "error");
      return;
    }
    state.draftRefs.push({
      asset_id: asset.asset_id || asset.id,
      role: "参考",
    });
    renderDraftRefs();
    setNotice("已加入本地草稿参考；保存草稿后写入。", "copper");
  }

  function archiveKindForFile(file) {
    const name = String((file && file.name) || "").toLowerCase();
    const dot = name.lastIndexOf(".");
    const suffix = dot >= 0 ? name.slice(dot) : "";
    if (ARCHIVE_IMAGE_SUFFIXES.has(suffix)) return "image";
    if (ARCHIVE_VIDEO_SUFFIXES.has(suffix)) return "video";
    const type = String((file && file.type) || "").toLowerCase();
    if (type.startsWith("image/")) return "image";
    if (type.startsWith("video/")) return "video";
    return "";
  }

  function archiveSourceValue() {
    return els.archiveSource ? els.archiveSource.value.trim() : "";
  }

  function syncArchiveSourceTags() {
    if (!els.archiveSourceTags) return;
    const value = archiveSourceValue();
    for (const button of els.archiveSourceTags.querySelectorAll(
      "[data-archive-source]"
    )) {
      button.setAttribute(
        "aria-pressed",
        String(button.dataset.archiveSource === value)
      );
    }
  }

  function setArchiveSource(value) {
    if (els.archiveSource) els.archiveSource.value = value;
    syncArchiveSourceTags();
  }

  function setArchiveWarning(message) {
    if (!els.archiveWarning) return;
    els.archiveWarning.hidden = !message;
    els.archiveWarning.textContent = message || "";
  }

  function isArchiveCurrent(target) {
    return Boolean(
      target &&
      state.archiveTarget === target &&
      els.archiveDialog &&
      els.archiveDialog.open &&
      target.episode === state.activeEpisode &&
      target.shotId === state.activeShotId
    );
  }

  function syncArchiveControls() {
    const busy = state.archiveBusy;
    const disabled = busy || !state.archiveTarget;
    if (els.archiveClose) els.archiveClose.disabled = busy;
    if (els.archiveFiles) els.archiveFiles.disabled = disabled;
    if (els.archiveSource) els.archiveSource.disabled = disabled;
    if (els.refreshArchive) els.refreshArchive.disabled = disabled;
    if (els.openImageArchive) els.openImageArchive.disabled = busy;
    if (els.openVideoArchive) els.openVideoArchive.disabled = busy;
    if (els.archiveSourceTags) {
      for (const button of els.archiveSourceTags.querySelectorAll("button")) {
        button.disabled = disabled;
      }
    }
    if (els.archiveInboxList) {
      for (const button of els.archiveInboxList.querySelectorAll("button")) {
        button.disabled = disabled;
      }
    }
  }

  function openArchive(kind) {
    if (state.archiveBusy) return;
    const shot = state.activeShot;
    if (!shot) {
      setNotice("请先选择镜头，再归档素材。", "copper");
      return;
    }
    if (!state.activeEpisode) {
      setNotice("当前分集未载入，暂不能归档。", "copper");
      return;
    }
    const targetKind = kind === "video" ? "video" : "image";
    state.archiveSeq += 1;
    state.archiveTarget = {
      shotId: shot.id,
      episode: state.activeEpisode,
      shotNumber: shotNumber(shot),
      title: storyboardTitleText(shot) || "未命名镜头",
      kind: targetKind,
    };
    state.archiveInventory = [];
    state.archiveInbox = [];
    if (els.archiveFiles) els.archiveFiles.value = "";
    setArchiveSource("");
    setArchiveWarning("");
    renderArchiveInventory();
    renderArchiveInbox();
    if (els.archiveContext) {
      els.archiveContext.textContent =
        `分集 ${state.archiveTarget.episode} · 镜头 ${state.archiveTarget.shotNumber}` +
        ` · ${state.archiveTarget.title} · 归档${targetKind === "video" ? "视频" : "图片"}`;
    }
    if (els.archiveStatus) {
      els.archiveStatus.textContent = "正在读取当前镜头的归档与收件箱…";
    }
    syncArchiveControls();
    if (!els.archiveDialog.open) els.archiveDialog.showModal();
    run(() => refreshArchive(state.archiveTarget));
  }

  async function refreshArchive(target = state.archiveTarget) {
    if (!target) return;
    const seq = ++state.archiveSeq;
    const [inventory, inbox] = await Promise.all([
      api(`/api/archive?shot_id=${encodeURIComponent(target.shotId)}`),
      api("/api/inbox"),
    ]);
    if (seq !== state.archiveSeq || !isArchiveCurrent(target)) return;
    state.archiveInventory = Array.isArray(inventory)
      ? inventory.filter((item) => item && item.relative_path)
      : [];
    state.archiveInbox = Array.isArray(inbox)
      ? inbox.filter((item) => item && item.relative_path)
      : [];
    renderArchiveInventory();
    renderArchiveInbox();
    if (els.archiveStatus) {
      els.archiveStatus.textContent =
        `已载入 ${state.archiveInventory.length} 个归档素材 · ` +
        `收件箱 ${state.archiveInbox.length} 项。`;
    }
    syncArchiveControls();
  }

  function renderArchiveInventory() {
    if (!els.archiveList) return;
    clear(els.archiveList);
    const items = state.archiveInventory.filter(
      (item) => item && item.relative_path
    );
    if (els.archiveCount) els.archiveCount.textContent = String(items.length);
    if (els.archiveEmpty) els.archiveEmpty.hidden = items.length > 0;
    for (const item of items) {
      const row = el("div", "archive-item");
      const head = el("div", "archive-item-head");
      head.append(
        el(
          "span",
          "archive-item-name",
          item.original_filename || baseName(item.relative_path)
        ),
        el("span", "count", item.asset_type === "video" ? "视频" : "图片")
      );
      const meta = el("div", "archive-item-meta");
      meta.append(
        el("span", "", `来源 ${item.source_tool || "未标注"}`),
        el("span", "", item.relative_path)
      );
      row.append(head, meta);
      row.title = String(item.relative_path || "");
      els.archiveList.append(row);
    }
  }

  function renderArchiveInbox() {
    if (!els.archiveInboxList) return;
    clear(els.archiveInboxList);
    const items = state.archiveInbox.filter(
      (item) => item && item.relative_path
    );
    if (els.archiveInboxCount) {
      els.archiveInboxCount.textContent = String(items.length);
    }
    if (els.archiveInboxEmpty) els.archiveInboxEmpty.hidden = items.length > 0;
    const target = state.archiveTarget;
    for (const item of items) {
      const row = el("div", "archive-inbox-item");
      const head = el("div", "archive-inbox-head");
      head.append(
        el("span", "archive-inbox-name", item.name || baseName(item.relative_path)),
        el("span", "count", item.asset_type === "video" ? "视频" : "图片")
      );
      const meta = el("div", "archive-inbox-meta");
      meta.append(
        el("span", "", `${formatSize(item.size)} · ${item.asset_id ? "已登记" : "未登记"}`),
        el("span", "", item.relative_path)
      );
      row.append(head, meta);
      if (target && item.asset_type === target.kind) {
        const actions = el("div", "archive-inbox-actions");
        const move = el("button", "quiet", "移入当前镜头归档");
        move.type = "button";
        move.disabled = state.archiveBusy;
        move.addEventListener("click", () =>
          run(() => moveArchiveInbox(target, item))
        );
        actions.append(move);
        row.append(actions);
      }
      els.archiveInboxList.append(row);
    }
  }

  async function archiveUpload(target, file, kind, sourceTool) {
    await ensureSession();
    const query = new URLSearchParams({
      shot_id: target.shotId,
      episode: target.episode,
      filename: file.name,
      kind,
    });
    if (sourceTool) query.set("source_tool", sourceTool);
    const response = await fetch(
      `/api/archive/upload?${query.toString()}`,
      {
        method: "POST",
        headers: {
          Accept: "application/json",
          "X-Canvas-Token": state.token,
          "Content-Type": "application/octet-stream",
        },
        body: file,
        credentials: "same-origin",
      }
    );
    const raw = await response.text();
    let data = null;
    if (raw) {
      try {
        data = JSON.parse(raw);
      } catch (error) {
        data = null;
      }
    }
    if (!response.ok) {
      const message =
        data && data.error
          ? data.error
          : `上传失败（HTTP ${response.status}）`;
      const error = new Error(message);
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  }

  async function uploadArchiveFiles(fileList) {
    const target = state.archiveTarget;
    if (!target || !isArchiveCurrent(target) || state.archiveBusy) return;
    const files = Array.from(fileList || []);
    if (files.length === 0) return;
    state.archiveBusy = true;
    syncArchiveControls();
    setArchiveWarning("");
    const sourceTool = archiveSourceValue();
    let uploaded = 0;
    let skipped = 0;
    let failure = null;
    try {
      for (let index = 0; index < files.length; index += 1) {
        if (!isArchiveCurrent(target)) break;
        const file = files[index];
        const kind = archiveKindForFile(file);
        if (!kind) {
          skipped += 1;
          if (els.archiveStatus) {
            els.archiveStatus.textContent = `已跳过不支持的文件：${file.name}`;
          }
          continue;
        }
        if (els.archiveStatus) {
          els.archiveStatus.textContent =
            `正在上传 ${index + 1}/${files.length}：${file.name}`;
        }
        const result = await archiveUpload(target, file, kind, sourceTool);
        if (result && result.warning) setArchiveWarning(result.warning);
        uploaded += 1;
      }
    } catch (error) {
      failure = error;
    }
    try {
      await loadAssets();
      await showInbox();
      if (isArchiveCurrent(target)) {
        await refreshArchive(target);
        if (els.archiveStatus) {
          els.archiveStatus.textContent =
            `已上传 ${uploaded} 个文件` +
            `${skipped ? `，跳过 ${skipped} 个` : ""}；` +
            "未改动版本或参考。";
        }
        if (uploaded > 0) {
          setNotice(
            `已归档 ${uploaded} 个文件到镜头 ${target.shotNumber}。`,
            "ok"
          );
        }
      }
    } finally {
      state.archiveBusy = false;
      syncArchiveControls();
      if (isArchiveCurrent(target) && els.archiveFiles) {
        els.archiveFiles.value = "";
      }
    }
    if (failure) throw failure;
  }

  async function moveArchiveInbox(target, item) {
    if (!target || !isArchiveCurrent(target) || state.archiveBusy) return;
    if (item.asset_type !== target.kind) {
      setNotice("只能移动与当前归档类型一致的素材。", "copper");
      return;
    }
    const sourceTool = archiveSourceValue();
    state.archiveBusy = true;
    syncArchiveControls();
    setArchiveWarning("");
    try {
      const body = {
        shot_id: target.shotId,
        episode: target.episode,
        kind: target.kind,
        relative_path: item.relative_path,
      };
      if (sourceTool) body.source_tool = sourceTool;
      const result = await api("/api/archive/inbox", {
        method: "POST",
        body,
      });
      if (result && result.warning) setArchiveWarning(result.warning);
      await loadAssets();
      await showInbox();
      if (isArchiveCurrent(target)) {
        await refreshArchive(target);
        setNotice(
          result && result.warning
            ? `已归档，但需留意：${result.warning}`
            : `已归档：${item.relative_path}`,
          result && result.warning ? "copper" : "ok"
        );
      }
    } finally {
      state.archiveBusy = false;
      syncArchiveControls();
    }
  }

  async function showCompare() {
    const shot = state.activeShot;
    const take = currentTake();
    if (!shot || !take) {
      setNotice("请先选择一个有版本的镜头。", "copper");
      return;
    }
    if (shot.takes.length < 2) {
      setNotice("该镜头只有一个版本，暂无可并排对比的版本。", "copper");
      return;
    }
    els.comparePanel.hidden = false;
    els.takeVideo.pause();
    const candidates = shot.takes.filter((item) => item.id !== take.id);
    const preferred =
      candidates.find((item) => item.id === shot.edit_take_id) ||
      candidates[candidates.length - 1] ||
      null;
    state.compareTakeId = preferred ? preferred.id : null;
    renderCompare();
    if (!$("compare-dialog").open) $("compare-dialog").showModal();
  }

  function renderCompare() {
    const shot = state.activeShot;
    const preview = currentTake();
    if (!shot || !preview) return;
    const candidates = shot.takes.filter((take) => take.id !== preview.id);
    if (
      !state.compareTakeId ||
      !candidates.some((take) => take.id === state.compareTakeId)
    ) {
      const edit = candidates.find((take) => take.id === shot.edit_take_id);
      state.compareTakeId = edit ? edit.id : candidates.length ? candidates[candidates.length - 1].id : null;
    }
    const other = findTake(shot, state.compareTakeId);

    clear(els.compareSelect);
    if (candidates.length === 0) {
      const option = el("option", "", "没有其他版本");
      option.value = "";
      els.compareSelect.append(option);
      els.compareSelect.disabled = true;
    } else {
      els.compareSelect.disabled = false;
      for (const take of candidates) {
        const option = el(
          "option",
          "",
          `V${take.version} · ${statusLabel(take.status)}`
        );
        option.value = take.id;
        els.compareSelect.append(option);
      }
      if (state.compareTakeId) els.compareSelect.value = state.compareTakeId;
    }

    setCompareVideo(els.compareA, els.compareAEmpty, preview);
    setCompareVideo(els.compareB, els.compareBEmpty, other);
    els.compareALabel.textContent = `当前预览 · V${preview.version} · ${statusLabel(preview.status)}`;
    els.compareBLabel.textContent = other
      ? `对比版本 · V${other.version} · ${statusLabel(other.status)}`
      : "对比版本 · 无";
  }

  function setCompareVideo(video, empty, take) {
    const available = Boolean(take && take.video && take.video.available && take.video.asset_id);
    if (available) {
      const url = mediaUrl(take.video.asset_id);
      if (video.getAttribute("src") !== url) {
        video.pause();
        video.src = url;
      }
      video.hidden = false;
      empty.hidden = true;
    } else {
      video.pause();
      video.removeAttribute("src");
      video.load();
      video.hidden = true;
      empty.hidden = false;
      empty.textContent = take ? "此版本没有可用视频。" : "没有可对比的版本。";
    }
  }

  function closeCompare() {
    if (!els.comparePanel) return;
    if ($("compare-dialog").open) $("compare-dialog").close();
    els.comparePanel.hidden = true;
    for (const video of [els.compareA, els.compareB]) {
      video.pause();
      video.removeAttribute("src");
      video.load();
    }
    state.compareTakeId = null;
  }

  function seamPairSelection() {
    const index = state.shots.findIndex((shot) => shot.id === state.activeShotId);
    if (index < 0) return null;
    if (els.seamDirection.value === "prev") {
      if (index === 0) return null;
      return { left: state.shots[index - 1].id, right: state.shots[index].id };
    }
    if (index + 1 >= state.shots.length) return null;
    return { left: state.shots[index].id, right: state.shots[index + 1].id };
  }

  function resetSeam(message) {
    state.seam = null;
    els.seamStatus.dataset.state = "idle";
    els.seamStatus.textContent = "未载入";
    els.seamBody.hidden = true;
    els.seamConfirm.checked = false;
    els.seamBind.disabled = true;
    els.seamLeftImage.removeAttribute("src");
    els.seamRightImage.removeAttribute("src");
    els.seamHint.textContent =
      message || "选择镜头后，点“载入接缝帧”。";
  }

  function updateSeamBind() {
    els.seamBind.disabled = !(state.seam && els.seamConfirm.checked);
    els.seamBind.textContent =
      state.seam && state.seam.bridge_status === "active"
        ? "重新绑定当前选择"
        : "记录当前绑定";
  }

  function renderSeam(seam) {
    const status = seam.bridge_status;
    els.seamStatus.dataset.state =
      status === "active" ? "active" : status === "stale" ? "stale" : "idle";
    els.seamStatus.textContent =
      status === "active" ? "已绑定" : status === "stale" ? "待复查" : "未绑定";
    els.seamHint.textContent =
      status === "stale"
        ? "当前剪辑选择与绑定记录不一致：请复查两侧边界帧后重新绑定。"
        : status === "active"
          ? "当前选择与绑定记录一致；边界帧来自本地视频缓存。"
          : "尚未绑定。确认两侧边界后，可显式记录当前选择。";
    els.seamBody.hidden = false;
    const stamp = Date.now();
    els.seamLeftImage.src = `${seam.left_frame_url}&_=${stamp}`;
    els.seamRightImage.src = `${seam.right_frame_url}&_=${stamp}`;
    els.seamLeftImage.alt = `上一镜真实尾帧：${seam.left_title}`;
    els.seamRightImage.alt = `下一镜真实首帧：${seam.right_title}`;
    els.seamLeftLabel.textContent =
      `左 · ${pad(seam.left_order)} ${seam.left_title} · 真实尾帧`;
    els.seamRightLabel.textContent =
      `右 · ${pad(seam.right_order)} ${seam.right_title} · 真实首帧`;
    els.seamOrder.textContent =
      `接缝 ${pad(seam.left_order)} → ${pad(seam.right_order)}`;
    const binding = seam.binding;
    els.seamBinding.textContent = binding
      ? `绑定 ${binding.left_take_id.slice(0, 8)}… → ${binding.right_take_id.slice(0, 8)}…`
      : "尚无绑定记录";
    els.seamConfirm.checked = false;
    updateSeamBind();
  }

  async function loadSeam() {
    const pair = seamPairSelection();
    if (!pair) {
      resetSeam("当前位置没有可检查的相邻镜头；请选择镜头或切换方向。");
      setNotice("没有可检查的相邻镜头。", "copper");
      return;
    }
    try {
      const seam = await api(
        `/api/seam?left=${encodeURIComponent(pair.left)}&right=${encodeURIComponent(pair.right)}`
      );
      state.seam = seam;
      renderSeam(seam);
    } catch (error) {
      resetSeam(error instanceof Error ? error.message : "接缝载入失败。");
      throw error;
    }
  }

  async function bindSeam() {
    const seam = state.seam;
    if (!seam) {
      setNotice("请先载入接缝。", "copper");
      return;
    }
    if (!els.seamConfirm.checked) {
      setNotice("请先勾选确认再绑定。", "copper");
      return;
    }
    const updated = await api("/api/seam/bridge", {
      method: "POST",
      body: { left: seam.left_shot_id, right: seam.right_shot_id },
    });
    state.seam = updated;
    renderSeam(updated);
    setNotice("接缝已绑定当前两个剪辑版本。", "ok");
  }

  async function forkCurrent() {
    const shot = state.activeShot;
    if (!shot) {
      setNotice("请先选择镜头。", "copper");
      return;
    }
    const body = { shot_id: shot.id };
    if (state.previewTakeId) body.source_take_id = state.previewTakeId;
    const forked = await api("/api/fork", { method: "POST", body });
    await refreshShot(forked.id);
    await loadShots();
    setNotice(
      `已新建 V${forked.version} 空白草稿；当前仅预览，需显式设为编辑版本。`,
      "copper"
    );
    setWorkspace("image");
  }

  async function selectTake() {
    const shot = state.activeShot;
    const take = currentTake();
    if (!shot || !take) {
      setNotice("请先预览一个版本。", "copper");
      return;
    }
    const result = await api("/api/select", {
      method: "POST",
      body: { shot_id: shot.id, take_id: take.id },
    });
    shot.edit_take_id = result.edit_take_id;
    showTake(take.id);
    await loadShots();
    setNotice(`编辑选择已设为 V${result.version}。`, "ok");
  }

  async function reviewCurrent(decision) {
    const shot = state.activeShot;
    const take = currentTake();
    if (!shot || !take) {
      setNotice("请先预览一个版本。", "copper");
      return;
    }
    const reviewed = await api("/api/review", {
      method: "POST",
      body: {
        shot_id: shot.id,
        take_id: take.id,
        decision,
        note: decision === "keep" ? "界面保留" : "界面重做",
      },
    });
    const index = shot.takes.findIndex((item) => item.id === reviewed.id);
    if (index >= 0) shot.takes[index] = reviewed;
    showTake(reviewed.id);
    await loadShots();
    setNotice(`V${reviewed.version} 已标记为“${decisionLabel(decision)}”。`, "ok");
  }

  async function refreshShot(preferredTakeId) {
    if (!state.activeShotId) return;
    const detail = await api(`/api/shots/${encodeURIComponent(state.activeShotId)}`);
    state.activeShot = detail;
    const preferred = findTake(detail, preferredTakeId);
    const take = preferred || pickDefaultTake(detail);
    showTake(take ? take.id : null);
    updateShotHighlight();
  }

  async function saveDraft() {
    const shot = state.activeShot;
    const take = currentTake();
    if (!shot || !take || take.status !== "draft") {
      setNotice("只能保存当前草稿版本。", "copper");
      return;
    }
    const body = {
      shot_id: shot.id,
      take_id: take.id,
      prompt: els.draftPrompt.value,
      model: els.draftModel.value,
      batch: els.draftBatch.value,
      references: state.draftRefs.map((reference) => ({
        asset_id: reference.asset_id,
        role: reference.role || "参考",
      })),
    };
    const durationRaw = els.draftDuration.value.trim();
    if (durationRaw !== "") {
      const duration = Number(durationRaw);
      if (!Number.isFinite(duration) || duration < 0) {
        setNotice("时长必须是非负数字。", "error");
        return;
      }
      body.duration = duration;
    }
    const saved = await api("/api/draft", { method: "POST", body });
    await refreshShot(saved.id);
    setNotice(`草稿 V${saved.version} 已保存。`, "ok");
  }

  async function savePrompt() {
    const shot = state.activeShot;
    const take = currentTake();
    if (!shot || !take || take.status !== "draft") {
      setNotice("提示词只能保存到草稿版本。", "copper");
      return;
    }
    const saved = await api("/api/draft", {
      method: "POST",
      body: {
        shot_id: shot.id,
        take_id: take.id,
        prompt: els.promptEditor.value,
      },
    });
    await refreshShot(saved.id);
    setNotice("提示词已保存到草稿。", "ok");
  }

  async function openAssetDialog() {
    const take = currentTake();
    if (!take || take.status !== "draft") {
      setNotice("请先预览草稿版本，再附加视频。", "copper");
      return;
    }
    const videos = state.assets.filter(
      (asset) => asset.asset_type === "video" && asset.available
    );
    const selected = findAsset(state.selectedAssetId);
    const candidate =
      selected && selected.asset_type === "video" && selected.available
        ? selected
        : videos[0] || null;
    state.attachAssetId = candidate ? candidate.asset_id || candidate.id : null;
    els.confirmReferences.checked = false;
    renderVideoAssetList();
    updateAttachButton();
    els.assetDialogNote.textContent = state.attachAssetId
      ? "请选择视频，勾选确认后附加。"
      : "素材库中没有可用视频，请先登记本地视频。";
    if (!els.assetDialog.open) els.assetDialog.showModal();
  }

  async function attachLocal(assetId) {
    const shot = state.activeShot;
    const take = currentTake();
    if (!shot || !take) {
      setNotice("请先选择镜头和草稿版本。", "copper");
      return;
    }
    if (take.status !== "draft") {
      setNotice("附加视频前请先预览草稿版本；已附加版本已锁定。", "copper");
      return;
    }
    if (!findAsset(assetId)) await loadAssets();
    const asset = findAsset(assetId);
    if (!asset) {
      setNotice("找不到该本地素材。", "error");
      return;
    }
    if (asset.asset_type !== "video") {
      setNotice("只能附加视频素材。", "error");
      return;
    }
    if (!asset.available) {
      setNotice("该视频素材当前不可用。", "error");
      return;
    }
    state.attachAssetId = asset.asset_id || asset.id;
    els.confirmReferences.checked = false;
    renderVideoAssetList();
    updateAttachButton();
    els.assetDialogNote.textContent = `已选择：${asset.relative_path}`;
    if (!els.assetDialog.open) els.assetDialog.showModal();
  }

  function renderVideoAssetList() {
    clear(els.videoAssetList);
    const videos = state.assets.filter(
      (asset) => asset.asset_type === "video" && asset.available
    );
    if (videos.length === 0) {
      els.videoAssetList.append(el("p", "hint", "没有可用视频素材。"));
      return;
    }
    for (const asset of videos) {
      const assetId = asset.asset_id || asset.id;
      const row = el("button", "video-asset");
      row.type = "button";
      row.dataset.selected = String(assetId === state.attachAssetId);
      const body = el("span");
      body.append(
        el("span", "name", asset.relative_path || assetId),
        el("span", "meta", `视频${asset.available ? "" : " · 不可用"}`)
      );
      row.append(body, el("span", "meta", assetId === state.attachAssetId ? "已选" : "选择"));
      row.addEventListener("click", () => {
        state.attachAssetId = assetId;
        els.confirmReferences.checked = false;
        renderVideoAssetList();
        updateAttachButton();
        els.assetDialogNote.textContent = `已选择：${asset.relative_path}`;
      });
      els.videoAssetList.append(row);
    }
  }

  function updateAttachButton() {
    els.confirmAttach.disabled = !(
      els.confirmReferences.checked && state.attachAssetId
    );
  }

  async function confirmAttach() {
    const shot = state.activeShot;
    const take = currentTake();
    if (!shot || !take || take.status !== "draft") {
      setNotice("当前预览不是草稿，不能附加。", "copper");
      return;
    }
    if (!state.attachAssetId || !els.confirmReferences.checked) {
      setNotice("请选择视频并勾选确认。", "copper");
      return;
    }
    els.confirmAttach.disabled = true;
    els.confirmAttach.textContent = "附加中…";
    try {
      const attached = await api("/api/attach", {
        method: "POST",
        body: {
          shot_id: shot.id,
          take_id: take.id,
          video_asset_id: state.attachAssetId,
          confirm_references: true,
        },
      });
      els.assetDialog.close();
      state.attachAssetId = null;
      els.confirmReferences.checked = false;
      await refreshShot(attached.id);
      await loadShots();
      setNotice(
        `V${attached.version} 已附加视频并锁定输入；如需要请显式设为编辑版本。`,
        "ok"
      );
    } finally {
      els.confirmAttach.textContent = "确认附加视频";
      updateAttachButton();
    }
  }

  async function renderDelivery(data) {
    const delivery = data === undefined ? await api("/api/delivery") : data;
    state.delivery = delivery;
    const shots = Array.isArray(delivery.shots) ? delivery.shots : [];
    const missing = Array.isArray(delivery.missing) ? delivery.missing : [];
    const latest = delivery.latest_delivery || null;

    els.deliveryState.textContent = delivery.complete
      ? "完整"
      : `${missing.length} 项待补`;
    clear(els.deliverySummary);
    const versionStat = el("div", "delivery-stat");
    versionStat.dataset.tone = latest ? "teal" : "copper";
    versionStat.append(
      el("span", "", "最新快照"),
      el("strong", "", latest ? `V${latest.version}` : "未建立")
    );
    const coverageStat = el("div", "delivery-stat");
    coverageStat.dataset.tone = delivery.complete ? "teal" : "copper";
    coverageStat.append(
      el("span", "", "镜头覆盖"),
      el("strong", "", `${shots.length - missing.length} / ${shots.length}`)
    );
    els.deliverySummary.append(versionStat, coverageStat);

    clear(els.deliveryList);
    for (const item of shots) {
      const row = el("div", "delivery-item");
      row.dataset.ok = String(!item.missing);
      row.append(
        el("span", "no", shotNumber(item)),
        el("span", "name", item.title),
        el("span", "flag", item.missing ? item.reason || "缺失" : `V${item.take_version ?? "—"}`)
      );
      els.deliveryList.append(row);
    }
    if (shots.length === 0) {
      els.deliveryList.append(el("p", "hint", "还没有镜头。"));
    }
    if (latest && latest.note) {
      els.deliveryList.append(el("p", "hint", `快照备注：${latest.note}`));
    }
  }

  async function snapshotDelivery() {
    const note = els.deliveryNote.value.trim();
    const snapshot = await api("/api/delivery/snapshot", {
      method: "POST",
      body: { note },
    });
    els.deliveryNote.value = "";
    await renderDelivery();
    await loadShots();
    setNotice(
      snapshot.complete
        ? `交付快照 V${snapshot.version} 已保存。`
        : `交付快照 V${snapshot.version} 已保存，但仍有 ${snapshot.missing.length} 个镜头待补。`,
      snapshot.complete ? "ok" : "copper"
    );
  }

  function renderDavinciExport(data, episode) {
    const report = els.davinciExportReport;
    if (!report) return;
    clear(report);
    const packaged = Number(data && data.packaged_count) || 0;
    const missing = Number(data && data.missing_count) || 0;
    report.dataset.tone = missing > 0 ? "copper" : "teal";
    report.append(
      el(
        "p",
        "davinci-path",
        `分集 ${episode} · ${data && data.output_path ? data.output_path : "未返回输出路径"}`
      )
    );
    const packagedRow = el("div", "davinci-stat");
    packagedRow.append(
      el("span", "", "已打包片段"),
      el("strong", "", String(packaged))
    );
    const missingRow = el("div", "davinci-stat");
    missingRow.append(
      el("span", "", "缺片"),
      el("strong", "", String(missing))
    );
    report.append(packagedRow, missingRow);
  }

  async function exportDavinci() {
    if (state.davinciBusy) return;
    const episode = state.activeEpisode;
    if (!episode) {
      setNotice("当前分集未载入，暂不能导出达芬奇交付包。", "copper");
      return;
    }
    state.davinciBusy = true;
    if (els.exportDavinci) els.exportDavinci.disabled = true;
    if (els.davinciExportReport) {
      clear(els.davinciExportReport);
      els.davinciExportReport.dataset.tone = "";
      els.davinciExportReport.append(
        el("p", "hint", `正在导出分集 ${episode} 的达芬奇交付包…`)
      );
    }
    try {
      const result = await api("/api/delivery/export", {
        method: "POST",
        body: { episode },
      });
      if (episode !== state.activeEpisode) return;
      renderDavinciExport(result, episode);
      const missing = Number(result && result.missing_count) || 0;
      setNotice(
        missing > 0
          ? `达芬奇交付包已导出，仍有 ${missing} 个缺片。`
          : "达芬奇交付包已导出。",
        missing > 0 ? "copper" : "ok"
      );
    } finally {
      state.davinciBusy = false;
      if (els.exportDavinci) els.exportDavinci.disabled = false;
    }
  }

  function showContext() {
    clear(els.contextList);
    const shot = state.activeShot;
    const take = currentTake();
    const editTake = shot ? findTake(shot, shot.edit_take_id) : null;
    const imageCount = state.assets.filter((asset) => asset.asset_type === "image").length;
    const videoCount = state.assets.filter((asset) => asset.asset_type === "video").length;
    const latest = state.delivery && state.delivery.latest_delivery;

    const rows = [];
    rows.push(["项目", state.session && state.session.project ? state.session.project : "未连接"]);
    rows.push(["本地服务", state.session ? state.session.origin : "同源"]);
    rows.push([
      "当前镜头",
      shot ? `${shotNumber(shot)} · ${shot.title}` : "未选择",
    ]);
    rows.push([
      "预览版本",
      take ? `V${take.version} · ${statusLabel(take.status)}` : "无",
    ]);
    rows.push([
      "编辑选择",
      editTake ? `V${editTake.version} · ${statusLabel(editTake.status)}` : "未设置",
    ]);
    rows.push(["参考图", take ? `${take.references.length} 张 · ${take.references_confirmed ? "已确认" : "未确认"}` : "—"]);
    rows.push([
      "视频",
      take && take.video && take.video.relative_path
        ? take.video.relative_path
        : "无可用视频",
    ]);
    rows.push(["素材", `图片 ${imageCount} · 视频 ${videoCount}`]);
    rows.push(["收件箱", `${state.inbox.length} 项`]);
    rows.push(["交付", latest ? `V${latest.version}${latest.note ? ` · ${latest.note}` : ""}` : "未建立"]);

    for (const [label, value] of rows) {
      const group = el("div");
      group.append(el("dt", "", label), el("dd", "", value));
      els.contextList.append(group);
    }
    els.contextToken.textContent = state.token
      ? "同源令牌 · 已载入"
      : "等待令牌";
  }

  function generateRequestText() {
    const shot = state.activeShot;
    if (!shot) {
      setNotice("请先选择镜头。", "copper");
      return;
    }
    const take = currentTake();
    const editable = Boolean(take && take.status === "draft");
    const prompt = editable ? els.draftPrompt.value : take ? take.prompt : "";
    const model = editable ? els.draftModel.value : take ? take.model : "";
    const duration = editable ? els.draftDuration.value : take ? take.duration : "";
    const batch = editable ? els.draftBatch.value : take ? take.batch : "";
    const references = editable
      ? state.draftRefs
      : take
        ? take.references
        : [];

    const lines = [];
    lines.push(`【镜头】${shotNumber(shot)} · ${shot.title}`);
    if (take) {
      lines.push(
        `【版本】V${take.version} · ${statusLabel(take.status)}${take.id === shot.edit_take_id ? " · 当前编辑选择" : " · 非编辑选择"}`
      );
    } else {
      lines.push("【版本】尚无版本");
    }
    lines.push(`【提示词】${prompt ? String(prompt) : "（未填写）"}`);
    lines.push(
      `【参数】模型 ${model || "未填"}｜时长 ${duration === "" || duration === null || duration === undefined ? "未填" : duration} 秒｜批次 ${batch || "未填"}`
    );
    lines.push(`【参考图 · ${references.length} 张】`);
    if (references.length === 0) {
      lines.push("（无）");
    } else {
      references.forEach((reference, index) => {
        const path = reference.relative_path || assetPath(reference.asset_id);
        lines.push(`${index + 1}. ${reference.role || "参考"}｜${path || reference.asset_id}`);
      });
    }
    if (take && take.review) {
      lines.push(
        `【审阅】${decisionLabel(take.review.decision)}${take.review.note ? `｜${take.review.note}` : ""}`
      );
    }
    lines.push("【备注】本文本由本地审片界面拼装，未调用模型，未传输媒体。");
    els.requestText.value = lines.join("\n");
    setNotice("已生成本地镜头需求文本。", "ok");
  }

  function buildDraftCopyText(shot, take, prompt) {
    const order = shotNumber(shot);
    const title = String(shot.title || "").trim();
    const lines = [
      `项目：${state.session && state.session.project ? state.session.project : "未连接"}`,
      `镜头：${order}`,
    ];
    if (title && title !== order && title !== `镜头 ${order}`) {
      lines.push(`标题：${title}`);
    }
    lines.push(`版本：V${take.version} 草稿`, "提示词：", String(prompt));
    return lines.join("\n");
  }

  async function copyPlainText(text, trigger) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (error) {
      // Fall through to the local temporary textarea.
    }
    const previousFocus = document.activeElement;
    const dialog = trigger && trigger.closest ? trigger.closest("dialog") : null;
    const temp = document.createElement("textarea");
    temp.value = text;
    temp.setAttribute("readonly", "");
    temp.style.position = "fixed";
    temp.style.top = "-1000px";
    temp.style.left = "-1000px";
    (dialog || document.body).append(temp);
    temp.focus();
    temp.select();
    let copied = false;
    try {
      copied =
        typeof document.execCommand === "function" &&
        document.execCommand("copy");
    } catch (error) {
      copied = false;
    }
    temp.remove();
    if (previousFocus && previousFocus.isConnected && previousFocus.focus) {
      previousFocus.focus();
    }
    return copied;
  }

  async function copyShotDraft(trigger) {
    const shot = state.activeShot;
    const take = currentTake();
    if (!shot || !take || take.status !== "draft") {
      setNotice("只能复制草稿版本的镜头草稿。", "copper");
      return;
    }
    const prompt = typeof take.prompt === "string" ? take.prompt : "";
    if (!prompt.trim()) {
      setNotice("当前草稿没有提示词，未复制。", "copper");
      return;
    }
    const copied = await copyPlainText(
      buildDraftCopyText(shot, take, prompt),
      trigger
    );
    setNotice(
      copied ? "镜头草稿已复制。" : "无法自动复制，请手动选择提示词。",
      copied ? "ok" : "copper"
    );
  }

  async function copyEditorDraft(trigger) {
    const shot = state.activeShot;
    const take = currentTake();
    if (!shot || !take || take.status !== "draft") {
      setNotice("只能复制草稿版本的镜头草稿。", "copper");
      return;
    }
    const prompt = els.draftPrompt.value;
    if (!prompt.trim()) {
      setNotice("提示词为空，未复制。", "copper");
      return;
    }
    const copied = await copyPlainText(
      buildDraftCopyText(shot, take, prompt),
      trigger
    );
    setNotice(
      copied ? "镜头草稿已复制。" : "无法自动复制，请手动选择提示词。",
      copied ? "ok" : "copper"
    );
  }

  async function copyRequestText() {
    if (!els.requestText.value.trim()) generateRequestText();
    const text = els.requestText.value;
    if (!text) return;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        throw new Error("clipboard unavailable");
      }
    } catch (error) {
      els.requestText.focus();
      els.requestText.select();
      const copied =
        typeof document.execCommand === "function" &&
        document.execCommand("copy");
      if (!copied) {
        setNotice("无法自动复制，请手动选择文本。", "copper");
        return;
      }
    }
    setNotice("镜头需求文本已复制。", "ok");
  }

  async function applyShotVisibility(shotId, deleted) {
    return api("/api/shot/visibility", {
      method: "POST",
      body: { shot_id: shotId, deleted: Boolean(deleted) },
    });
  }

  async function saveDescription() {
    const shot = state.activeShot;
    if (!shot) {
      setNotice("请先选择镜头。", "copper");
      return;
    }
    if (state.trackedBusy) {
      setNotice("上一项镜头操作尚未完成。", "copper");
      return;
    }
    const shotId = shot.id;
    const previousDescription = shot.description;
    state.trackedBusy = true;
    syncTrackedControls();
    try {
      const saved = await api("/api/shot/description", {
        method: "POST",
        body: { shot_id: shotId, description: els.shotDescription.value },
      });
      if (state.activeShot && state.activeShot.id === shotId) {
        state.activeShot.description = saved.description;
        setDescriptionField(saved.description);
        renderWorkspaceContext();
      }
      const target = state.shots.find((item) => item.id === shotId);
      if (target) target.description = saved.description;
      syncStoryboardSavedDescription(
        shotId,
        previousDescription,
        saved.description
      );
      setNotice("镜头描述已保存。", "ok");
    } finally {
      state.trackedBusy = false;
      syncTrackedControls();
    }
  }

  async function deleteActiveShot() {
    const shot = state.activeShot;
    if (!shot) {
      setNotice("请先选择镜头。", "copper");
      return;
    }
    if (state.trackedBusy) {
      setNotice("上一项镜头操作尚未完成。", "copper");
      return;
    }
    const label = shotLabel(shot);
    if (!window.confirm(`确认删除镜头 ${label}？原始素材会保留，可在当前页面用 Ctrl+Z 恢复。`)) return;
    const neighbor = neighborShotId(shot.id);
    state.trackedBusy = true;
    syncTrackedControls();
    try {
      await applyShotVisibility(shot.id, true);
      rememberHistory({ kind: "delete", shotId: shot.id, label });
      await loadShots();
      if (neighbor && state.activeShotId !== neighbor) await selectShot(neighbor);
      setNotice(`已删除镜头 ${label}；可用撤销恢复。`, "ok");
    } finally {
      state.trackedBusy = false;
      syncTrackedControls();
    }
  }

  async function stepHistory(direction) {
    if (state.trackedBusy) {
      setNotice("上一项镜头操作尚未完成。", "copper");
      return;
    }
    const undo = direction === "undo";
    const source = undo ? history.undo : history.redo;
    const target = undo ? history.redo : history.undo;
    const entry = source[source.length - 1];
    if (!entry) {
      setNotice(
        undo ? "没有可撤销的镜头操作。" : "没有可重做的镜头操作。",
        "copper"
      );
      return;
    }
    state.trackedBusy = true;
    syncTrackedControls();
    try {
      const deleted = undo
        ? entry.kind === "create"
        : entry.kind === "delete";
      const preferred = deleted
        ? (state.activeShotId === entry.shotId ? neighborShotId(entry.shotId) : null)
        : entry.shotId;
      await applyShotVisibility(entry.shotId, deleted);
      source.pop();
      target.push(entry);
      await loadShots();
      if (preferred && state.activeShotId !== preferred) await selectShot(preferred);
      setNotice(
        `${undo ? "已撤销" : "已重做"}${entry.kind === "create" ? "新建" : "删除"} ${entry.label}。`,
        "ok"
      );
    } finally {
      state.trackedBusy = false;
      syncTrackedControls();
    }
  }

  function toggleShortcutsDialog() {
    if (!els.shortcutsDialog) return;
    if (els.shortcutsDialog.open) {
      els.shortcutsDialog.close();
      return;
    }
    els.shortcutsDialog.showModal();
  }

  function storyboardShortcutAllowed(event) {
    if (!event || event.defaultPrevented || event.repeat) return false;
    if (event.isComposing || event.keyCode === 229) return false;
    if (
      typeof event.getModifierState === "function" &&
      event.getModifierState("AltGraph")
    ) {
      return false;
    }
    if (activeWorkspace() !== "script") return false;
    if (els.storyboardPrintView && !els.storyboardPrintView.hidden) {
      return false;
    }
    if (hasOpenModal()) {
      const open = document.querySelector("dialog[open]");
      if (!els.shortcutsDialog || open !== els.shortcutsDialog) return false;
    }
    return true;
  }

  function storyboardShortcutShotId(event) {
    const target = event.target;
    if (target instanceof Element) {
      const row = target.closest(".storyboard-row");
      if (row && els.storyboardBody && els.storyboardBody.contains(row)) {
        return row.dataset.shotId || state.activeShotId;
      }
    }
    return state.activeShotId;
  }

  function handleStoryboardShortcut(event) {
    if (!storyboardShortcutAllowed(event)) return;
    if (
      event.key === "?" &&
      !event.altKey &&
      !event.ctrlKey &&
      !event.metaKey
    ) {
      if (!isEditableTarget(event.target)) {
        event.preventDefault();
        toggleShortcutsDialog();
      }
      return;
    }
    if (document.querySelector("dialog[open]")) return;
    if (!event.altKey || event.ctrlKey || event.metaKey) return;
    const key = String(event.key || "").toLowerCase();
    const shotId = storyboardShortcutShotId(event);
    const needShot = () => {
      if (shotId) return true;
      setNotice("请先选择镜头。", "copper");
      return false;
    };
    if (key === "s") {
      event.preventDefault();
      if (!shotId && state.shots.length > 0) {
        needShot();
        return;
      }
      if (event.shiftKey) {
        run(() => insertStoryboardShot(shotId, { above: true, focusDescription: true }));
      } else {
        run(() => insertStoryboardShot(shotId, { focusDescription: true }));
      }
      return;
    }
    if (key === "d" && !event.shiftKey) {
      event.preventDefault();
      if (!needShot()) return;
      run(() => copyStoryboardShot(shotId));
      return;
    }
    if (
      (key === "backspace" || key === "delete") &&
      !event.shiftKey
    ) {
      event.preventDefault();
      if (!needShot()) return;
      run(() => deleteEmptyStoryboardShot(shotId));
      return;
    }
    if (key === "arrowup" && !event.shiftKey) {
      event.preventDefault();
      if (!needShot()) return;
      run(() => moveStoryboardShot(shotId, -1));
      return;
    }
    if (key === "arrowdown" && !event.shiftKey) {
      event.preventDefault();
      if (!needShot()) return;
      run(() => moveStoryboardShot(shotId, 1));
      return;
    }
    if (key === "b" && !event.shiftKey) {
      event.preventDefault();
      run(toggleEpisodeScript());
    }
  }

  function bindStoryboardShortcuts() {
    document.addEventListener("keydown", handleStoryboardShortcut, { capture: true });
    const addButton = $("add-storyboard-shot");
    if (addButton) {
      addButton.addEventListener("click", () => {
        run(() =>
          insertStoryboardShot(state.activeShotId, { focusDescription: true })
        );
      });
    }
  }

  function bindEvents() {
    bindStoryboardShortcuts();
    document.querySelectorAll("[data-dialog]").forEach((button) => {
      button.addEventListener("click", () => $(button.dataset.dialog).showModal());
    });
    document.querySelectorAll("[data-close]").forEach((button) => {
      button.addEventListener("click", () => button.closest("dialog").close());
    });
    document.querySelectorAll("[data-tab-target]").forEach((button) => {
      button.addEventListener("click", () => {
        for (const tab of button.closest("[role='tablist']").querySelectorAll("[data-tab-target]")) {
          tab.setAttribute("aria-selected", String(tab === button));
          $(tab.dataset.tabTarget).hidden = tab !== button;
        }
      });
    });
    els.episodeSelect.addEventListener("change", () => {
      run(() => selectEpisode(els.episodeSelect.value));
    });
    els.newEpisode.addEventListener("click", () => {
      if (state.episodeBusy || state.importBusy) return;
      showNewEpisodeError("");
      els.newEpisodeId.value = "";
      els.newEpisodeDialog.showModal();
      els.newEpisodeId.focus();
    });
    els.newEpisodeForm.addEventListener("submit", (event) => {
      event.preventDefault();
      run(createEpisode);
    });
    els.newEpisodeId.addEventListener("input", () => {
      showNewEpisodeError("");
    });
    if (els.toggleEpisodeScript) {
      els.toggleEpisodeScript.addEventListener("click", () => {
        run(toggleEpisodeScript);
      });
    }
    if (els.episodeScriptText) {
      els.episodeScriptText.addEventListener("input", () => {
        scheduleEpisodeScriptSave();
      });
      els.episodeScriptText.addEventListener("blur", () => {
        run(flushEpisodeScript);
      });
    }
    if (els.episodeScriptPreviewToggle) {
      els.episodeScriptPreviewToggle.addEventListener("click", () => {
        setEpisodeScriptMode("preview");
      });
    }
    if (els.episodeScriptEditToggle) {
      els.episodeScriptEditToggle.addEventListener("click", () => {
        setEpisodeScriptMode("edit");
        if (els.episodeScriptText) els.episodeScriptText.focus();
      });
    }
    if (els.episodeScriptFile) {
      els.episodeScriptFile.addEventListener("change", () => {
        run(readEpisodeScriptFile);
      });
    }
    if (els.togglePublicAssets) {
      els.togglePublicAssets.addEventListener("click", () => {
        run(togglePublicAssets);
      });
    }
    if (els.publicAssetFilter) {
      els.publicAssetFilter.addEventListener("click", (event) => {
        const button = event.target.closest
          ? event.target.closest("[data-public-asset-category]")
          : null;
        if (!button) return;
        const category = button.dataset.publicAssetCategory || "";
        if (!["character", "scene", "prop"].includes(category)) return;
        state.publicAssetCategory = category;
        syncPublicAssetCategories();
        renderPublicAssets();
        run(flushPublicAssetDescriptions);
      });
    }
    if (els.newPublicAsset) {
      els.newPublicAsset.addEventListener("click", togglePublicAssetForm);
    }
    if (els.publicAssetForm) {
      els.publicAssetForm.addEventListener("submit", (event) => {
        event.preventDefault();
        run(createPublicAsset);
      });
    }
    if (els.publicAssetCancel) {
      els.publicAssetCancel.addEventListener("click", closePublicAssetForm);
    }
    els.openStoryboardImport.addEventListener("click", openStoryboardImport);
    if (els.storyboardFilter) {
      els.storyboardFilter.addEventListener("input", () => {
        storyboardFilterValue = els.storyboardFilter.value;
        renderStoryboard();
      });
    }
    if (els.storyboardStatusFilter) {
      els.storyboardStatusFilter.addEventListener("change", () => {
        storyboardStatusValue = els.storyboardStatusFilter.value;
        renderStoryboard();
      });
    }
    if (els.storyboardColumnsToggle) {
      els.storyboardColumnsToggle.addEventListener("click", () => {
        if (!els.storyboardColumnChoices) return;
        const open = els.storyboardColumnChoices.hidden;
        els.storyboardColumnChoices.hidden = !open;
        els.storyboardColumnsToggle.setAttribute(
          "aria-expanded",
          String(open)
        );
      });
    }
    if (els.storyboardColumnChoices) {
      els.storyboardColumnChoices.addEventListener("change", (event) => {
        const input = event.target;
        if (!(input instanceof HTMLInputElement)) return;
        const key = input.dataset.storyboardColumnToggle;
        if (!key) return;
        if (input.checked) storyboardHiddenColumns.delete(key);
        else storyboardHiddenColumns.add(key);
        applyStoryboardColumns();
      });
    }
    if (els.storyboardBody) {
      els.storyboardBody.addEventListener("keydown", (event) => {
        const control = event.target instanceof Element
          ? event.target.closest("[data-storyboard-field]")
          : null;
        if (!control || !els.storyboardBody.contains(control)) return;
        if (
          event.key !== "Enter" ||
          event.isComposing ||
          event.keyCode === 229
        ) {
          return;
        }
        if (control.tagName === "TEXTAREA" && event.shiftKey) return;
        const row = control.closest(".storyboard-row");
        if (!row) return;
        event.preventDefault();
        flushStoryboardSave(row.dataset.shotId);
        focusStoryboardControl(row, control.dataset.storyboardField);
      });
    }
    els.storyboardImportText.addEventListener("input", () => {
      if (state.importFile) clearStoryboardImportFile();
      invalidateImportPreview(
        "文本已变更，请重新预览；尚未写入任何镜头。"
      );
    });
    els.storyboardImportFile.addEventListener("change", () => {
      run(chooseStoryboardImportFile);
    });
    els.storyboardImportPreview.addEventListener("click", () => {
      run(previewStoryboardImport);
    });
    els.storyboardImportConfirm.addEventListener("click", () => {
      run(commitStoryboardImport);
    });
    els.printStoryboard.addEventListener("click", openStoryboardPrint);
    els.closeStoryboardPrint.addEventListener("click", closeStoryboardPrint);
    els.printStoryboardRun.addEventListener("click", () => {
      run(exportStoryboardPdf);
    });
    window.addEventListener("afterprint", restoreStoryboardPrintTitle);
    for (const [key, render] of [["shot", renderShotList], ["version", () => renderVersionStrip(currentTake())], ["ref", () => renderReferencePage(currentTake())]]) {
      for (const [name, delta] of [["prev", -1], ["next", 1]]) {
        $(`${key}-${name}`).addEventListener("click", () => {
          state[`${key}Page`] += delta;
          render();
        });
      }
    }
    document.querySelectorAll("[data-workspace-target]").forEach((button) => {
      button.addEventListener("click", () => {
        setWorkspace(button.dataset.workspaceTarget);
      });
    });
    $("open-draft").addEventListener("click", () => {
      setWorkspace("image");
      if (els.draftPrompt && !els.draftPrompt.hidden) els.draftPrompt.focus();
    });
    els.imageForkBtn.addEventListener("click", () => run(forkCurrent));
    els.videoAttach.addEventListener("click", () => run(openAssetDialog));
    els.shotDescription.addEventListener("input", renderWorkspaceContext);
    els.copyShotDraft.addEventListener("click", () => {
      copyShotDraft(els.copyShotDraft).catch(fail);
    });
    els.copyEditorDraft.addEventListener("click", () => {
      copyEditorDraft(els.copyEditorDraft).catch(fail);
    });
    $("open-details").addEventListener("click", () => $("details-dialog").showModal());
    $("open-seam").addEventListener("click", () => {
      $("seam-dialog").showModal();
      run(loadSeam);
    });
    $("compare-dialog").addEventListener("close", closeCompare);
    els.referencePreviewZoom.addEventListener("click", () => {
      const actual = !els.referencePreviewViewport.classList.contains("is-actual");
      els.referencePreviewViewport.classList.toggle("is-actual", actual);
      els.referencePreviewZoom.setAttribute("aria-pressed", String(actual));
      els.referencePreviewZoom.textContent = actual ? "适应窗口" : "原始尺寸";
      els.referencePreviewViewport.scrollTop = 0;
      els.referencePreviewViewport.scrollLeft = 0;
    });
    els.referencePreviewDialog.addEventListener("close", () => {
      els.referencePreviewImage.removeAttribute("src");
      els.referencePreviewImage.alt = "";
      els.referencePreviewViewport.classList.remove("is-actual");
      els.referencePreviewZoom.setAttribute("aria-pressed", "false");
      els.referencePreviewZoom.textContent = "原始尺寸";
    });
    els.refreshInbox.addEventListener("click", () => run(() => showInbox()));
    els.refreshAssets.addEventListener("click", () => run(() => loadAssets()));
    els.snapshotDelivery.addEventListener("click", () => run(snapshotDelivery));
    els.exportDavinci.addEventListener("click", () => run(exportDavinci));
    els.openImageArchive.addEventListener("click", () => openArchive("image"));
    els.openVideoArchive.addEventListener("click", () => openArchive("video"));
    els.archiveFiles.addEventListener("change", () => {
      run(() => uploadArchiveFiles(els.archiveFiles.files));
    });
    els.archiveDropzone.addEventListener("click", (event) => {
      if (event.target === els.archiveFiles || els.archiveFiles.disabled) return;
      els.archiveFiles.click();
    });
    els.archiveDropzone.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      if (!els.archiveFiles.disabled) els.archiveFiles.click();
    });
    els.archiveDropzone.addEventListener("dragover", (event) => {
      event.preventDefault();
      if (!els.archiveFiles.disabled) {
        els.archiveDropzone.dataset.active = "true";
      }
    });
    els.archiveDropzone.addEventListener("dragleave", () => {
      delete els.archiveDropzone.dataset.active;
    });
    els.archiveDropzone.addEventListener("drop", (event) => {
      event.preventDefault();
      delete els.archiveDropzone.dataset.active;
      if (els.archiveFiles.disabled) return;
      const files = event.dataTransfer
        ? event.dataTransfer.files
        : null;
      run(() => uploadArchiveFiles(files));
    });
    els.archiveSource.addEventListener("input", syncArchiveSourceTags);
    for (const button of els.archiveSourceTags.querySelectorAll(
      "[data-archive-source]"
    )) {
      button.addEventListener("click", () => {
        if (state.archiveBusy) return;
        setArchiveSource(button.dataset.archiveSource || "");
      });
    }
    els.refreshArchive.addEventListener("click", () => {
      if (!state.archiveTarget || state.archiveBusy) return;
      run(() => refreshArchive(state.archiveTarget));
    });
    els.archiveDialog.addEventListener("cancel", (event) => {
      if (state.archiveBusy) {
        event.preventDefault();
        setNotice("归档操作尚未完成，请稍候。", "copper");
      }
    });
    els.archiveDialog.addEventListener("close", () => {
      state.archiveSeq += 1;
      state.archiveTarget = null;
      state.archiveInventory = [];
      state.archiveInbox = [];
      setArchiveWarning("");
      renderArchiveInventory();
      renderArchiveInbox();
      syncArchiveControls();
    });
    els.previewBtn.addEventListener("click", () =>
      run(() => {
        if (!state.previewTakeId) {
          setNotice("当前没有可预览的版本。", "copper");
          return;
        }
        showTake(state.previewTakeId);
      })
    );
    els.selectTake.addEventListener("click", () => run(selectTake));
    els.reviewKeep.addEventListener("click", () => run(() => reviewCurrent("keep")));
    els.reviewRedo.addEventListener("click", () => run(() => reviewCurrent("redo")));
    els.compareToggle.addEventListener("click", () => run(showCompare));
    els.compareClose.addEventListener("click", closeCompare);
    els.compareSelect.addEventListener("change", () => {
      state.compareTakeId = els.compareSelect.value || null;
      renderCompare();
    });
    els.seamLoad.addEventListener("click", () => run(loadSeam));
    els.seamDirection.addEventListener("change", () => {
      resetSeam("方向已切换；点“载入接缝帧”检查新的一对镜头。");
    });
    els.seamConfirm.addEventListener("change", updateSeamBind);
    els.seamBind.addEventListener("click", () => run(bindSeam));
    for (const image of [els.seamLeftImage, els.seamRightImage]) {
      image.addEventListener("error", () => {
        if (!els.seamBody.hidden) {
          els.seamHint.textContent =
            "边界帧载入失败；请确认本地 ffmpeg 可用且两侧版本都有视频。";
        }
      });
    }
    els.forkBtn.addEventListener("click", () => run(forkCurrent));
    els.saveDraft.addEventListener("click", () => run(saveDraft));
    els.openAssetDialog.addEventListener("click", () => run(openAssetDialog));
    els.savePrompt.addEventListener("click", () => run(savePrompt));
    els.addRef.addEventListener("click", () => run(addSelectedAssetReference));
    els.generateText.addEventListener("click", () => run(generateRequestText));
    els.copyText.addEventListener("click", () => run(copyRequestText));
    els.cancelAttach.addEventListener("click", () => els.assetDialog.close());
    els.confirmReferences.addEventListener("change", updateAttachButton);
    els.confirmAttach.addEventListener("click", () => run(confirmAttach));
    els.assetDialog.addEventListener("close", () => {
      state.attachAssetId = null;
      els.confirmReferences.checked = false;
      updateAttachButton();
    });
    els.takeVideo.addEventListener("error", () => {
      if (!els.takeVideo.hidden) {
        setNotice("视频加载失败；本地素材可能已缺失。", "error");
      }
    });
    els.saveShotDescription.addEventListener("click", () => run(saveDescription));
    els.deleteShot.addEventListener("click", () => run(deleteActiveShot));
    document.addEventListener("keydown", (event) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      const key = String(event.key || "").toLowerCase();
      const undo = key === "z" && !event.shiftKey;
      const redo = key === "y" || (key === "z" && event.shiftKey);
      if (!undo && !redo) return;
      if (isEditableTarget(event.target) || hasOpenModal()) return;
      event.preventDefault();
      run(() => stepHistory(undo ? "undo" : "redo"));
    });
  }

  boot();
})();
