"use strict";

(() => {
  const CATEGORY_LABELS = {
    all: "全部",
    character: "人物",
    scene: "场景",
    prop: "道具",
  };
  const CATEGORIES = ["character", "scene", "prop"];
  const IMAGE_SUFFIX_RE = /\.(png|jpe?g|webp|gif|bmp|tiff?)$/i;
  const SOURCE_TOOL_DEFAULT = "";
  const OWNER_SAVE_DELAY = 600;
  const METADATA_SAVE_DELAY = 650;
  const STORYBOARD_EDIT_DELAY = 350;
  const STORYBOARD_EDIT_FIELDS = [
    "description",
    "shot_size",
    "camera_move",
    "planned_duration",
    "characters",
    "scene",
    "narration",
    "audio_bgm",
    "notes",
  ];
  const SHOT_SIZE_FALLBACK = [
    "空", "大远景", "远景", "全景", "中景", "近景", "特写", "大特写",
  ];
  const CAMERA_MOVE_FALLBACK = [
    "空", "固定", "推", "拉", "摇", "移", "跟", "升降", "手持", "其他",
  ];

  function asText(value) {
    return value === undefined || value === null ? "" : String(value);
  }

  function shotText(value) {
    const text = asText(value).trim();
    return /^[-—–－]+$/.test(text) ? "" : text;
  }

  function errorMessage(error) {
    return error instanceof Error ? error.message : String(error);
  }

  function categoryLabel(value) {
    return CATEGORY_LABELS[value] || "全部";
  }

  function safeMediaUrl(value) {
    const url = asText(value);
    if (!url || url.charAt(0) !== "/" || url.indexOf("//") === 0) return "";
    if (url.indexOf("\\") >= 0) return "";
    return url;
  }

  function mediaUrl(assetId) {
    return `/media/${encodeURIComponent(asText(assetId))}`;
  }

  function formatSize(value) {
    const bytes = Number(value);
    if (!Number.isFinite(bytes) || bytes < 0) return "—";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function baseName(relativePath) {
    const parts = asText(relativePath).split("/");
    return parts[parts.length - 1] || "未命名图片";
  }

  function createElement(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearNode(node) {
    if (node) node.replaceChildren();
  }

  function normalizeTemplate(item) {
    const source = item && typeof item === "object" ? item : {};
    const template = {};
    for (const key of Object.keys(source)) {
      template[key] = asText(source[key]);
    }
    return template;
  }

  function sameTemplate(left, right) {
    const a = normalizeTemplate(left);
    const b = normalizeTemplate(right);
    const aKeys = Object.keys(a);
    const bKeys = Object.keys(b);
    if (aKeys.length !== bKeys.length) return false;
    for (const key of aKeys) {
      if (!Object.prototype.hasOwnProperty.call(b, key)) return false;
      if (a[key] !== b[key]) return false;
    }
    return true;
  }

  function normalizeAsset(item) {
    const source = item && typeof item === "object" ? item : {};
    return {
      id: asText(source.id),
      category: asText(source.category),
      name: asText(source.name),
      description: asText(source.description),
      selected_asset_id: source.selected_asset_id
        ? asText(source.selected_asset_id)
        : "",
      thumbnail_url: safeMediaUrl(source.thumbnail_url),
      template: normalizeTemplate(source.template),
      structured: Boolean(source.structured),
      legacy_description: asText(source.legacy_description),
    };
  }

  function normalizeImage(item) {
    const source = item && typeof item === "object" ? item : {};
    const assetId = asText(source.asset_id || source.id);
    return {
      asset_id: assetId,
      id: assetId,
      public_asset_id: asText(source.public_asset_id),
      relative_path: asText(source.relative_path),
      asset_type: asText(source.asset_type),
      suffix: asText(source.suffix),
      available: Boolean(source.available),
      thumbnail_url: safeMediaUrl(source.thumbnail_url),
      prompt: asText(source.prompt),
      revision_note: asText(source.revision_note),
      source_tool: asText(source.source_tool),
      created_at: asText(source.created_at),
      is_selected: Boolean(source.is_selected),
    };
  }

  function normalizeInbox(item) {
    const source = item && typeof item === "object" ? item : {};
    return {
      name: asText(source.name),
      relative_path: asText(source.relative_path),
      asset_type: asText(source.asset_type),
      asset_id: source.asset_id ? asText(source.asset_id) : "",
      size: source.size,
      available: Boolean(source.available),
    };
  }

  function normalizeTask(item) {
    const source = item && typeof item === "object" ? item : {};
    const handoff = asText(source.handoff_text || source.handoff);
    return {
      id: asText(source.id || source.task_id),
      status: asText(source.status),
      target_type: asText(source.target_type),
      target_id: asText(source.target_id),
      prompt: asText(source.prompt),
      revision_note: asText(source.revision_note),
      handoff_text: handoff,
      provider: asText(source.provider),
    };
  }

  function storyboardEditValues(shot) {
    const source = shot && typeof shot === "object" ? shot : {};
    const choice = (value) => (value ? asText(value) : "空");
    return {
      description: asText(source.description),
      shot_size: choice(source.shot_size),
      camera_move: choice(source.camera_move),
      planned_duration:
        source.planned_duration === null ||
        source.planned_duration === undefined
          ? ""
          : asText(source.planned_duration),
      characters: asText(source.characters),
      scene: asText(source.scene),
      narration: asText(source.narration),
      audio_bgm: asText(source.audio_bgm),
      notes: asText(source.notes),
    };
  }

  function storyboardEditDirty(draft) {
    if (!draft || !draft.values || !draft.baseline) return false;
    return STORYBOARD_EDIT_FIELDS.some(
      (key) => asText(draft.values[key]) !== asText(draft.baseline[key])
    );
  }

  function normalizeShot(item) {
    const source = item && typeof item === "object" ? item : {};
    const takes = Array.isArray(source.takes) ? source.takes : [];
    return {
      id: asText(source.id),
      shot_number: Number(source.shot_number) || 0,
      title: asText(source.title),
      description: asText(source.description),
      shot_size: asText(source.shot_size),
      camera_move: asText(source.camera_move),
      planned_duration: source.planned_duration,
      characters: asText(source.characters),
      scene: asText(source.scene),
      narration: asText(source.narration),
      audio_bgm: asText(source.audio_bgm),
      notes: asText(source.notes),
      order: Number(source.order) || 0,
      thumbnail_url: safeMediaUrl(source.thumbnail_url),
      selected_image_id: asText(
        source.selected_image_id || source.selected_asset_id
      ),
      selected_image_thumbnail_url: safeMediaUrl(
        source.selected_image_thumbnail_url
      ),
      public_assets: Array.isArray(source.public_assets)
        ? source.public_assets
        : [],
      takes,
    };
  }

  function shotLabel(shot) {
    if (!shot) return "未选择镜头";
    const literal = asText(shot.shot_number).trim();
    if (literal) return `镜头 ${literal}`;
    return `镜头 ${(shot.order || 0) + 1}`;
  }

  function latestDraftTake(shot) {
    const takes = shot && Array.isArray(shot.takes) ? shot.takes : [];
    let draft = null;
    for (const take of takes) {
      if (!take || take.status !== "draft") continue;
      if (!draft || Number(take.version) >= Number(draft.version)) {
        draft = take;
      }
    }
    return draft;
  }

  function sameFields(left, right) {
    return (
      asText(left && left.prompt) === asText(right && right.prompt) &&
      asText(left && left.revision_note) === asText(right && right.revision_note) &&
      asText(left && left.source_tool) === asText(right && right.source_tool)
    );
  }

  function buildInstructionText(prompt, revision, description, descriptionLabel) {
    const parts = [];
    const descriptionText = asText(description).trim();
    if (descriptionText) {
      parts.push(`${descriptionLabel || "描述"}：\n${descriptionText}`);
    }
    const promptText = asText(prompt).trim();
    if (promptText) parts.push(`提示词：\n${promptText}`);
    const revisionText = asText(revision).trim();
    if (revisionText) {
      parts.push(`修改意见：\n${revisionText}`);
    }
    return parts.join("\n\n");
  }

  class ImageWorkspace {
    constructor(options) {
      this.options = options || {};
      this.mounted = false;
      this.els = {};
      const ids = {
        tabPublic: "image-tab-public",
        tabShot: "image-tab-shot",
        panelPublic: "image-panel-public",
        panelShot: "image-panel-shot",
        publicStage: "image-public-stage",
        shotSidebar: "image-shot-sidebar",
        shotStatus: "image-shot-status",
        shotEpisode: "image-shot-episode",
        shotEmpty: "image-shot-empty",
        shotList: "image-shot-list",
        shotAdd: "image-shot-add",
        shotDeleteDialog: "image-shot-delete-dialog",
        shotDeleteTitle: "image-shot-delete-title",
        shotDeleteSummary: "image-shot-delete-summary",
        shotDeleteConfirm: "image-shot-delete-confirm",
        shotDeleteCancel: "image-shot-delete-cancel",
        shotStage: "image-shot-stage",
        shotTitle: "image-shot-title",
        shotSubtitle: "image-shot-subtitle",
        shotState: "image-shot-state",
        shotAutosave: "image-shot-autosave",
        shotEditToggle: "image-shot-edit-toggle",
        shotEditor: "image-shot-editor",
        shotEditorDone: "image-shot-edit-done",
        shotEditDescription: "image-shot-edit-description",
        shotEditSize: "image-shot-edit-size",
        shotEditMove: "image-shot-edit-move",
        shotEditDuration: "image-shot-edit-duration",
        shotEditCharacters: "image-shot-edit-characters",
        shotEditScene: "image-shot-edit-scene",
        shotEditNarration: "image-shot-edit-narration",
        shotEditAudio: "image-shot-edit-audio",
        shotEditNotes: "image-shot-edit-notes",
        shotMeta: "image-shot-context-meta",
        shotDescription: "image-shot-context-description",
        shotSize: "image-shot-context-size",
        shotMove: "image-shot-context-move",
        shotDuration: "image-shot-context-duration",
        shotCharacters: "image-shot-context-characters",
        shotScene: "image-shot-context-scene",
        shotNarration: "image-shot-context-narration",
        shotAudio: "image-shot-context-audio",
        shotNotes: "image-shot-context-notes",
        shotPublicCount: "image-shot-public-count",
        shotPublicAssets: "image-shot-public-assets",
        shotPublicEmpty: "image-shot-public-empty",
        shotPool: "image-shot-pool",
        shotPoolFilter: "image-shot-pool-filter",
        shotPoolCount: "image-shot-pool-count",
        shotPoolItems: "image-shot-pool-items",
        shotPoolEmpty: "image-shot-pool-empty",
        shotRefs: "image-shot-refs",
        shotRefCount: "image-shot-ref-count",
        shotRefList: "image-shot-ref-list",
        publicStatus: "image-public-status",
        assetFilter: "image-asset-filter",
        gallery: "image-public-gallery",
        galleryGrid: "image-gallery-grid",
        galleryCount: "image-gallery-count",
        galleryStatus: "image-gallery-status",
        galleryEmpty: "image-gallery-empty",
        assetNew: "image-asset-new",
        assetExtract: "image-asset-extract",
        assetForm: "image-asset-form",
        assetCategory: "image-asset-category",
        assetName: "image-asset-name",
        assetCancel: "image-asset-cancel",
        detailBack: "image-detail-back",
        ownerName: "image-owner-name",
        ownerStatus: "image-owner-status",
        ownerState: "image-owner-state",
        ownerFields: "image-owner-fields",
        ownerDescriptionField: "image-owner-description-field",
        ownerDescription: "image-owner-description",
        uploadFiles: "image-upload-files",
        uploadPick: "image-upload-pick",
        uploadStatus: "image-upload-status",
        stageStatus: "image-stage-status",
        candidateGrid: "image-candidate-grid",
        candidateCount: "image-candidate-count",
        candidateEmpty: "image-candidate-empty",
        inbox: "image-inbox",
        inboxList: "image-inbox-list",
        inboxCount: "image-inbox-count",
        inboxEmpty: "image-inbox-empty",
        inboxRefresh: "image-inbox-refresh",
        detailsEmpty: "image-details-empty",
        detailsFields: "image-details-fields",
        detailsPreview: "image-details-preview",
        detailsZoom: "image-details-zoom",
        detailsThumb: "image-details-thumb",
        detailsPath: "image-details-path",
        detailsState: "image-details-state",
        detailsSelect: "image-details-select",
        detailsSaveState: "image-details-save-state",
        detailsPrompt: "image-details-prompt",
        generationPrompt: "image-generation-prompt",
        detailsRevision: "image-details-revision",
        detailsGenerate: "image-details-generate",
        detailsNextVersion: "image-details-next-version",
        copyPrompt: "image-details-copy-prompt",
        taskBlock: "image-task-block",
        taskPending: "image-task-pending",
        taskPendingCount: "image-task-pending-count",
        taskClose: "image-task-close",
        taskList: "image-task-list",
        taskCount: "image-task-count",
        taskEmpty: "image-task-empty",
        lightbox: "image-lightbox",
        lightboxImage: "image-lightbox-image",
        lightboxPath: "image-lightbox-path",
        lightboxClose: "image-lightbox-close",
      };
      for (const key of Object.keys(ids)) {
        this.els[key] = document.getElementById(ids[key]);
      }
      this.epoch = 0;
      this.projectKey = "";
      this.ownerSeq = 0;
      this.assetsSeq = 0;
      this.galleryCountsSeq = 0;
      this.imagesSeq = 0;
      this.inboxSeq = 0;
      this.assets = [];
      this.ownerId = "";
      this.owner = null;
      this.images = [];
      this.selectedImageId = "";
      this.inbox = [];
      this.category = "character";
      this.createBusy = false;
      this.extractBusy = false;
      this.uploadBusy = false;
      this.inboxBusy = false;
      this.selectBusy = false;
      this.view = "gallery";
      this.tasks = [];
      this.tasksSeq = 0;
      this.tasksContext = null;
      this.taskStripOpen = false;
      this.taskBusy = false;
      this.generationBusy = false;
      this.taskActionBusy = new Set();
      this.ownerDirty = false;
      this.ownerLegacy = false;
      this.ownerTimer = null;
      this.ownerSaveSeq = 0;
      this.ownerPending = null;
      this.ownerChain = Promise.resolve();
      this.metadataTimers = new Map();
      this.metadataDrafts = new Map();
      this.metadataSeq = new Map();
      this.metadataPending = new Map();
      this.metadataStates = new Map();
      this.metadataChain = Promise.resolve();
      this.mode = "public";
      this.episode = "";
      this.shots = [];
      this.activeShot = null;
      this.shotId = "";
      this.shotEditorOpen = false;
      this.shotEditorDrafts = new Map();
      this.shotSeq = 0;
      this.shotImagesSeq = 0;
      this.loadedShotId = "";
      this.pendingDelete = null;
      this.shotRefBusy = false;
      this.publicOwnerSnapshot = "";
      this.shotPoolAssets = [];
      this.shotPoolSelectedIds = [];
      this.shotPoolCategory = "all";
      this.shotPoolSeq = 0;
      this.shotPoolBusy = false;
      this.shotPoolContext = "";
    }

    mount() {
      if (this.mounted) return;
      this.mounted = true;
      this.bind();
      this.render();
    }

    contextKey() {
      return typeof this.options.contextKey === "function"
        ? asText(this.options.contextKey())
        : "";
    }

    requestEpoch() {
      this.epoch += 1;
      return this.epoch;
    }

    currentProject() {
      return this.projectKey || this.contextKey();
    }

    background(task) {
      const promise = Promise.resolve().then(task);
      if (typeof this.options.run === "function") {
        this.options.run(() => promise);
        return;
      }
      promise.catch((error) => this.notice(errorMessage(error), "error"));
    }

    api(path, options) {
      if (typeof this.options.api !== "function") {
        throw new Error("缺少 API 适配器");
      }
      return this.options.api(path, options || {});
    }

    async ensureSession() {
      if (typeof this.options.ensureSession === "function") {
        await this.options.ensureSession();
      }
    }

    token() {
      return typeof this.options.getToken === "function"
        ? asText(this.options.getToken())
        : "";
    }

    notice(message, kind) {
      if (typeof this.options.notice === "function") {
        this.options.notice(message, kind || "ok");
      }
    }

    invalidateSidebar(assetId, description) {
      if (typeof this.options.invalidatePublicAssets === "function") {
        this.options.invalidatePublicAssets(
          assetId || "",
          typeof description === "string" ? description : undefined
        );
      }
    }

    setStatus(element, text, kind) {
      if (!element) return;
      element.textContent = text;
      if (kind) element.dataset.state = kind;
      else delete element.dataset.state;
    }

    setPublicStatus(text, kind) {
      this.setStatus(this.els.publicStatus, text, kind);
    }

    setStageStatus(text, kind) {
      this.setStatus(this.els.stageStatus, text, kind);
    }

    setUploadStatus(text, kind) {
      this.setStatus(this.els.uploadStatus, text, kind);
    }

    setSaveState(assetId) {
      const element = this.els.detailsSaveState;
      if (!element) return;
      const state = this.metadataStates.get(assetId);
      element.textContent = state ? state.text : "已保存";
      element.dataset.state = state ? state.kind : "saved";
    }

    filteredAssets() {
      return this.category === "all"
        ? this.assets
        : this.assets.filter((asset) => asset.category === this.category);
    }

    currentImage() {
      return (
        this.images.find((image) => image.asset_id === this.selectedImageId) ||
        null
      );
    }

    imageSource(image) {
      if (!image) return "";
      const thumbnail = safeMediaUrl(image.thumbnail_url);
      if (thumbnail) return thumbnail;
      if (image.available && image.asset_type === "image") {
        return mediaUrl(image.asset_id);
      }
      return "";
    }

    bind() {
      const els = this.els;
      if (els.tabPublic) {
        els.tabPublic.addEventListener("click", () =>
          this.background(() => this.switchTab("public"))
        );
      }
      if (els.tabShot) {
        els.tabShot.addEventListener("click", () =>
          this.background(() => this.switchTab("shot"))
        );
      }
      if (els.assetFilter) {
        els.assetFilter.addEventListener("click", (event) => {
          const button = event.target.closest("[data-image-category]");
          if (!button) return;
          const category = button.getAttribute("data-image-category") || "";
          if (category !== "all" && !CATEGORIES.includes(category)) return;
          this.category = category;
          this.syncCategoryButtons();
          this.background(() => this.showGallery());
        });
      }
      if (els.shotAdd) {
        els.shotAdd.addEventListener("click", () =>
          this.background(() => this.insertShot(this.shotId))
        );
      }
      if (els.shotList) {
        els.shotList.addEventListener("click", (event) => {
          const insert = event.target.closest("[data-image-shot-insert]");
          if (insert) {
            event.preventDefault();
            const shotId =
              insert.getAttribute("data-image-shot-insert") || "";
            this.background(() => this.insertShot(shotId));
            return;
          }
          const remove = event.target.closest("[data-image-shot-delete]");
          if (remove) {
            event.preventDefault();
            const shotId =
              remove.getAttribute("data-image-shot-delete") || "";
            this.background(() => this.requestShotDelete(shotId));
            return;
          }
          const button = event.target.closest("[data-image-shot-id]");
          if (!button) return;
          const shotId = button.getAttribute("data-image-shot-id") || "";
          this.background(() => this.selectShot(shotId));
        });
      }
      if (els.shotDeleteConfirm) {
        els.shotDeleteConfirm.addEventListener("click", () =>
          this.background(() => this.confirmShotDelete())
        );
      }
      if (els.shotDeleteCancel) {
        els.shotDeleteCancel.addEventListener("click", () =>
          this.closeShotDeleteDialog()
        );
      }
      if (els.shotDeleteDialog) {
        els.shotDeleteDialog.addEventListener("close", () => {
          this.pendingDelete = null;
          if (els.shotDeleteConfirm) els.shotDeleteConfirm.disabled = false;
        });
      }
      if (els.shotPublicAssets) {
        els.shotPublicAssets.addEventListener("click", (event) => {
          const button = event.target.closest("[data-image-public-asset]");
          if (!button) return;
          const assetId = button.getAttribute("data-image-public-asset") || "";
          this.background(() => this.openPublicAsset(assetId));
        });
      }
      if (els.shotPoolFilter) {
        els.shotPoolFilter.addEventListener("click", (event) => {
          const button = event.target.closest("[data-image-pool-category]");
          if (!button) return;
          const category =
            button.getAttribute("data-image-pool-category") || "all";
          if (category !== "all" && !CATEGORIES.includes(category)) return;
          this.shotPoolCategory = category;
          this.renderShotPool();
        });
      }
      if (els.shotPoolItems) {
        els.shotPoolItems.addEventListener("click", (event) => {
          const button = event.target.closest("[data-image-pool-id]");
          if (!button || button.disabled) return;
          const assetId = button.getAttribute("data-image-pool-id") || "";
          this.background(() => this.toggleShotPoolAsset(assetId));
        });
      }
      if (els.shotRefList) {
        els.shotRefList.addEventListener("click", (event) => {
          const button = event.target.closest("[data-image-ref-move]");
          if (!button) return;
          const assetId = button.getAttribute("data-image-ref-id") || "";
          const direction = button.getAttribute("data-image-ref-move");
          this.background(() => this.moveShotReference(assetId, direction));
        });
      }
      if (els.assetNew) {
        els.assetNew.addEventListener("click", () => this.toggleAssetForm());
      }
      if (els.assetCancel) {
        els.assetCancel.addEventListener("click", () => this.closeAssetForm());
      }
      if (els.assetForm) {
        els.assetForm.addEventListener("submit", (event) => {
          event.preventDefault();
          this.background(() => this.createAsset());
        });
      }
      if (els.assetCategory) {
        els.assetCategory.addEventListener("change", () =>
          this.renderAssetFormFields()
        );
      }
      if (els.assetExtract) {
        els.assetExtract.addEventListener("click", () =>
          this.background(() => this.extractAssets())
        );
      }
      if (els.ownerFields) {
        els.ownerFields.addEventListener("input", (event) => {
          const input = event.target.closest("[data-image-owner-field]");
          if (!input) return;
          this.ownerTemplateInput(
            input.getAttribute("data-image-owner-field"),
            input.value
          );
        });
        els.ownerFields.addEventListener("focusout", () =>
          this.background(() => this.flushOwner())
        );
      }
      if (els.ownerDescription) {
        els.ownerDescription.addEventListener("input", () =>
          this.ownerDescriptionInput()
        );
        els.ownerDescription.addEventListener("blur", () =>
          this.background(() => this.flushOwner())
        );
      }
      if (els.uploadFiles) {
        els.uploadFiles.addEventListener("change", () => {
          const files = els.uploadFiles.files;
          this.background(() => this.uploadFiles(files));
        });
      }
      if (els.galleryGrid) {
        els.galleryGrid.addEventListener("click", (event) => {
          if (event.target.closest("[data-image-create]")) {
            this.openAssetForm();
            return;
          }
          const card = event.target.closest("[data-image-gallery-id]");
          if (!card) return;
          const assetId = card.getAttribute("data-image-gallery-id") || "";
          this.background(() => this.openGalleryCard(assetId));
        });
      }
      if (els.detailBack) {
        els.detailBack.addEventListener("click", () =>
          this.background(() => this.showGallery())
        );
      }
      if (els.detailsGenerate) {
        els.detailsGenerate.addEventListener("click", () =>
          this.background(() => this.createGenerationTask(false))
        );
      }
      if (els.detailsNextVersion) {
        els.detailsNextVersion.addEventListener("click", () =>
          this.background(() => this.createGenerationTask(true))
        );
      }
      if (els.taskPending) {
        els.taskPending.addEventListener("click", () => {
          this.taskStripOpen = true;
          this.renderTasks();
        });
      }
      if (els.taskClose) {
        els.taskClose.addEventListener("click", () => {
          this.taskStripOpen = false;
          this.renderTasks();
        });
      }
      const contextToggle = document.getElementById(
        "image-shot-context-toggle"
      );
      if (contextToggle && els.shotStage) {
        contextToggle.addEventListener("click", () => {
          const stage = els.shotStage;
          const expanded = stage.dataset.shotContext !== "expanded";
          stage.dataset.shotContext = stage.dataset.shotContext === "expanded"
            ? "collapsed"
            : "expanded";
          contextToggle.setAttribute("aria-expanded", String(expanded));
          contextToggle.textContent = expanded ? "收起" : "展开";
        });
      }
      if (els.shotEditToggle) {
        els.shotEditToggle.addEventListener("click", () =>
          this.background(() => this.toggleShotEditor())
        );
      }
      if (els.shotEditor) {
        const editInput = (event) => {
          const input = event.target.closest("[data-storyboard-edit-field]");
          if (!input) return;
          this.shotEditorInput(
            input.getAttribute("data-storyboard-edit-field") || "",
            input.value
          );
        };
        els.shotEditor.addEventListener("input", editInput);
        els.shotEditor.addEventListener("change", editInput);
        els.shotEditor.addEventListener("focusout", () =>
          this.background(() => this.flushShotEditor())
        );
      }
      if (els.shotEditorDone) {
        els.shotEditorDone.addEventListener("click", () =>
          this.background(() => this.finishShotEditor())
        );
      }
      if (els.taskList) {
        els.taskList.addEventListener("click", (event) => {
          const copy = event.target.closest("[data-image-task-copy]");
          if (copy) {
            const taskId = copy.getAttribute("data-image-task-copy") || "";
            this.background(() => this.copyTask(taskId, copy));
            return;
          }
          const complete = event.target.closest("[data-image-task-complete]");
          if (complete) {
            const card = complete.closest(".image-task-card");
            const input = card
              ? card.querySelector("[data-image-task-file]")
              : null;
            if (input) input.click();
            return;
          }
          const cancel = event.target.closest("[data-image-task-cancel]");
          if (cancel) {
            const taskId = cancel.getAttribute("data-image-task-cancel") || "";
            this.background(() => this.cancelGenerationTask(taskId));
          }
        });
        els.taskList.addEventListener("change", (event) => {
          const input = event.target.closest("[data-image-task-file]");
          if (!input) return;
          const taskId = input.getAttribute("data-image-task-file") || "";
          const file = input.files && input.files[0] ? input.files[0] : null;
          input.value = "";
          if (file) {
            this.background(() => this.completeTaskFile(taskId, file));
          }
        });
      }
      if (els.inboxRefresh) {
        els.inboxRefresh.addEventListener("click", () =>
          this.background(() => this.loadInbox())
        );
      }
      if (els.inboxList) {
        els.inboxList.addEventListener("click", (event) => {
          const button = event.target.closest("[data-image-inbox-path]");
          if (!button) return;
          const relativePath = button.getAttribute("data-image-inbox-path");
          if (!relativePath) return;
          this.background(() => this.moveInbox(relativePath));
        });
      }
      if (els.candidateGrid) {
        els.candidateGrid.addEventListener("click", (event) => {
          const preview = event.target.closest("[data-image-preview-id]");
          if (preview) {
            const previewId = preview.getAttribute("data-image-preview-id");
            if (previewId) {
              this.background(() => this.selectCandidate(previewId, true));
            }
            return;
          }
          const finalize = event.target.closest("[data-image-final-id]");
          if (finalize) {
            if (finalize.disabled) return;
            const finalizeId =
              finalize.getAttribute("data-image-final-id") || "";
            if (finalizeId) {
              this.background(() => this.finalizeCandidate(finalizeId));
            }
            return;
          }
          const pick = event.target.closest("[data-image-candidate-id]");
          if (!pick) return;
          const assetId = pick.getAttribute("data-image-candidate-id") || "";
          this.background(() => this.selectCandidate(assetId, false));
        });
        els.candidateGrid.addEventListener("dblclick", (event) => {
          const card = event.target.closest("[data-image-candidate-id]");
          if (!card) return;
          const assetId =
            card.getAttribute("data-image-candidate-id") || "";
          const image = this.images.find(
            (item) => item.asset_id === assetId
          );
          if (image) this.openLightbox(image);
        });
      }
      if (els.detailsSelect) {
        els.detailsSelect.addEventListener("click", () =>
          this.background(() => this.selectFinal())
        );
      }
      for (const trigger of [els.detailsPreview, els.detailsZoom]) {
        if (trigger) {
          trigger.addEventListener("click", () => this.openLightbox());
        }
      }
      if (els.copyPrompt) {
        els.copyPrompt.addEventListener("click", () =>
          this.background(() => this.copyPrompt())
        );
      }
      const metadataFields = [
        [els.detailsPrompt, "prompt"],
        [els.detailsRevision, "revision_note"],
      ];
      for (const [input, field] of metadataFields) {
        if (!input) continue;
        input.setAttribute("data-image-metadata-field", field);
        input.addEventListener("input", () => this.metadataInput(field, input.value));
        input.addEventListener("blur", () =>
          this.background(() => this.flushMetadataFor(this.selectedImageId))
        );
      }
      if (els.lightboxClose) {
        els.lightboxClose.addEventListener("click", () => this.closeLightbox());
      }
      if (els.lightbox) {
        els.lightbox.addEventListener("close", () => this.resetLightbox());
        els.lightbox.addEventListener("keydown", (event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            this.closeLightbox();
          }
        });
      }
    }

    render() {
      this.syncCategoryButtons();
      this.renderAssets();
      this.renderOwner();
      this.renderCandidates();
      this.renderDetails(true);
      this.renderInbox();
      this.renderShots();
      this.renderShotContext();
      this.renderTasks();
      this.activateTab(this.mode);
      this.syncControls();
    }

    syncCategoryButtons() {
      const filter = this.els.assetFilter;
      if (!filter) return;
      for (const button of filter.querySelectorAll("[data-image-category]")) {
        button.setAttribute(
          "aria-pressed",
          String(button.getAttribute("data-image-category") === this.category)
        );
      }
    }

    activateTab(tab) {
      const mode = tab === "shot" ? "shot" : "public";
      const shotMode = mode === "shot";
      this.mode = mode;
      if (this.els.tabPublic) {
        this.els.tabPublic.setAttribute(
          "aria-selected",
          String(mode === "public")
        );
      }
      if (this.els.tabShot) {
        this.els.tabShot.setAttribute(
          "aria-selected",
          String(mode === "shot")
        );
      }
      if (this.els.panelPublic) {
        this.els.panelPublic.hidden = false;
        this.els.panelPublic.dataset.mode = mode;
        this.els.panelPublic.dataset.view = shotMode ? "detail" : this.view;
        this.els.panelPublic.setAttribute(
          "aria-labelledby",
          mode === "shot" ? "image-tab-shot" : "image-tab-public"
        );
      }
      if (this.els.panelShot) this.els.panelShot.hidden = true;
      if (this.els.publicStage) {
        this.els.publicStage.hidden = shotMode || this.view !== "detail";
      }
      if (this.els.shotSidebar) this.els.shotSidebar.hidden = false;
      if (this.els.shotStage) this.els.shotStage.hidden = false;
      const stage = document.getElementById("image-stage");
      if (stage) {
        stage.setAttribute(
          "aria-label",
          shotMode ? "镜头生图与候选图片" : "公共资产图片"
        );
      }
      if (this.els.uploadPick) {
        this.els.uploadPick.setAttribute(
          "aria-label",
          shotMode ? "选择当前镜头图片" : "选择公共资产图片"
        );
      }
      if (this.els.detailsPreview) {
        this.els.detailsPreview.setAttribute(
          "aria-label",
          shotMode ? "放大预览当前镜头图片" : "放大预览公共资产图片"
        );
      }
      const details = document.getElementById("image-details");
      if (details) {
        details.setAttribute(
          "aria-label",
          shotMode ? "选中镜头图片详情" : "选中图片详情"
        );
      }
    }

    async switchTab(tab) {
      const next = tab === "shot" ? "shot" : "public";
      if (next === this.mode) {
        if (next === "public" && this.assets.length === 0) {
          await this.loadAssets({ selectFirst: true });
        } else if (next === "shot" && this.shotId && !this.loadedShotId) {
          await this.loadShotImages();
        }
        return;
      }
      await this.flushPending();
      if (this.mode === "public") this.publicOwnerSnapshot = this.ownerId;
      this.activateTab(next);
      this.clearOwner();
      if (next === "shot") {
        await this.loadAssets();
        await this.loadShots();
      } else {
        await this.loadAssets({
          selectId: this.publicOwnerSnapshot,
          selectFirst: true,
        });
        await this.loadInbox();
      }
    }

    async open(options) {
      if (!this.mounted) this.mount();
      const project = this.contextKey();
      if (project !== this.projectKey) {
        await this.flushPending();
        this.resetForProject(project);
      }
      this.requestEpoch();
      await this.flushPending();
      const requested =
        asText(options && options.mode) ||
        this.pendingMode() ||
        this.mode ||
        "public";
      await this.enterMode(requested);
      await this.loadInbox();
    }

    pendingMode() {
      if (typeof this.options.intendedMode !== "function") return "";
      return asText(this.options.intendedMode());
    }

    readShotContext() {
      const raw =
        typeof this.options.shotContext === "function"
          ? this.options.shotContext()
          : null;
      const source = raw && typeof raw === "object" ? raw : {};
      return {
        shots: Array.isArray(source.shots) ? source.shots : [],
        shot:
          source.shot && typeof source.shot === "object" ? source.shot : null,
        episode: asText(source.episode),
      };
    }

    async enterMode(mode) {
      const next = mode === "shot" ? "shot" : "public";
      if (this.mode === "public" && next !== "public") {
        this.publicOwnerSnapshot = this.ownerId;
      }
      this.activateTab(next);
      this.clearOwner();
      if (next === "shot") {
        await this.loadAssets();
        await this.loadShots();
      } else {
        await this.loadAssets({
          selectId: this.publicOwnerSnapshot,
          selectFirst: true,
        });
      }
    }

    async refreshShotContext() {
      if (typeof this.options.refreshShot !== "function") return;
      await this.options.refreshShot();
    }

    async refreshEpisode() {
      if (!this.mounted || this.mode !== "shot") return;
      await this.flushPending();
      await this.loadShots();
    }

    async loadShots(preferredId) {
      const context = this.readShotContext();
      const episodeChanged = context.episode !== this.episode;
      this.episode = context.episode;
      this.shots = context.shots;
      let shot = context.shot;
      const requestedId = asText(preferredId) || this.shotId;
      const target = this.shots.some((item) => item.id === requestedId) ? requestedId : "";
      if (!shot && target && typeof this.options.selectShot === "function") {
        await this.options.selectShot(target);
        shot = this.readShotContext().shot;
      }
      if (!shot && target) {
        shot = this.shots.find((item) => item.id === target) || null;
      }
      if (
        !shot &&
        this.shots.length > 0 &&
        typeof this.options.selectShot === "function"
      ) {
        await this.options.selectShot(this.shots[0].id);
        shot = this.readShotContext().shot;
      }
      this.shotId = shot ? asText(shot.id) : "";
      this.activeShot = shot;
      this.renderShots();
      this.renderShotContext();
      if (episodeChanged) {
        await this.refreshShotContext();
        const refreshed = this.readShotContext();
        if (refreshed.episode !== this.episode) {
          await this.loadShots(preferredId);
          return;
        }
        this.shots = refreshed.shots;
        if (refreshed.shot) {
          this.activeShot = refreshed.shot;
          this.shotId = asText(refreshed.shot.id);
        }
        this.renderShots();
        this.renderShotContext();
      }
      if (this.shotId) {
        await this.loadShotImages();
      } else {
        this.images = [];
        this.selectedImageId = "";
        this.renderCandidates();
        this.renderDetails(true);
      }
    }

    async selectShot(shotId) {
      const id = asText(shotId);
      if (!id) return;
      if (id !== this.shotId) await this.flushPending();
      if (typeof this.options.selectShot === "function") {
        await this.options.selectShot(id);
      }
      const context = this.readShotContext();
      this.episode = context.episode;
      this.activeShot =
        context.shot && context.shot.id === id
          ? context.shot
          : this.shots.find((item) => item.id === id) || null;
      this.shotId = id;
      this.images = [];
      this.selectedImageId = "";
      this.renderShots();
      this.renderShotContext();
      await this.loadShotImages();
    }

    shotDurationLabel(shot) {
      const duration = shotText(shot && shot.planned_duration);
      if (!duration) return "";
      const numeric = Number(duration);
      return Number.isFinite(numeric) ? `${numeric}s` : duration;
    }

    shotMetaParts(shot, includeNarration) {
      const parts = [
        shot && shot.shot_size,
        shot && shot.camera_move,
        this.shotDurationLabel(shot),
      ];
      if (includeNarration) parts.push(shot && shot.narration);
      return parts.map((value) => shotText(value)).filter(Boolean);
    }

    renderShots() {
      const list = this.els.shotList;
      if (!list) return;
      clearNode(list);
      if (this.els.shotStatus) {
        this.els.shotStatus.textContent =
          this.shots.length > 0 ? `${this.shots.length} 镜` : "未载入";
      }
      if (this.els.shotEpisode) {
        this.els.shotEpisode.textContent = this.episode
          ? `分集 · ${this.episode}`
          : "未载入分集。";
      }
      if (this.els.shotEmpty) this.els.shotEmpty.hidden = this.shots.length > 0;
      this.shots.forEach((shot, index) => {
        if (!shot || !shot.id) return;
        const item = createElement("li", "image-shot-row");
        const button = createElement("button", "image-shot-item");
        button.type = "button";
        button.setAttribute("data-image-shot-id", shot.id);
        button.setAttribute(
          "aria-current",
          String(shot.id === this.shotId)
        );
        const order = createElement(
          "span",
          "image-shot-order",
          String(index + 1)
        );
        const meta = createElement("span", "image-shot-meta");
        const inline = this.shotMetaParts(shot, true).join(" · ");
        meta.append(
          createElement(
            "span",
            "image-shot-name",
            shot.description || shot.title || `镜头 ${index + 1}`
          )
        );
        if (inline) {
          meta.append(createElement("span", "image-shot-sub", inline));
        }
        button.append(order, meta);
        const actions = createElement("div", "image-shot-row-actions");
        const insert = createElement("button", "quiet", "插入");
        insert.type = "button";
        insert.title = `在${shotLabel(shot)}后插入新镜头`;
        insert.setAttribute("data-image-shot-insert", shot.id);
        insert.setAttribute("aria-label", insert.title);
        const remove = createElement("button", "quiet danger", "删除");
        remove.type = "button";
        remove.title = `删除${shotLabel(shot)}`;
        remove.setAttribute("data-image-shot-delete", shot.id);
        remove.setAttribute("aria-label", remove.title);
        actions.append(insert, remove);
        item.append(button, actions);
        list.append(item);
      });
    }

    shotMutationSnapshot(shotId) {
      return {
        project: this.contextKey(),
        episode: this.episode,
        shotId: asText(shotId),
      };
    }

    shotMutationContextMatches(snapshot) {
      if (!snapshot) return false;
      const context = this.readShotContext();
      return (
        snapshot.project === this.contextKey() &&
        snapshot.episode === this.episode &&
        context.episode === snapshot.episode
      );
    }

    async insertShot(shotId) {
      if (this.shotEditorMutationBlock()) return;
      const anchor = asText(shotId) || this.shotId;
      const snapshot = this.shotMutationSnapshot(anchor);
      await this.flushPending();
      if (this.shotEditorMutationBlock()) return;
      if (!this.shotMutationContextMatches(snapshot)) {
        this.notice("当前分集已变化，未插入镜头。", "copper");
        return;
      }
      if (typeof this.options.insertShot !== "function") return;
      try {
        await this.options.insertShot(anchor, { focusDescription: false });
        await this.loadShots();
      } catch (error) {
        this.notice(`插入镜头失败：${errorMessage(error)}`, "error");
      }
    }

    shotDeleteSnapshot(shotId) {
      return this.shotMutationSnapshot(shotId);
    }

    shotDeleteContextMatches(snapshot) {
      if (!this.shotMutationContextMatches(snapshot)) return false;
      return (
        Boolean(snapshot.shotId) &&
        this.shots.some((item) => item.id === snapshot.shotId)
      );
    }

    async requestShotDelete(shotId) {
      const shotIdText = asText(shotId);
      if (!shotIdText) return;
      if (this.shotEditorMutationBlock()) return;
      await this.flushPending();
      if (this.shotEditorMutationBlock()) return;
      const snapshot = this.shotDeleteSnapshot(shotId);
      if (!this.shotDeleteContextMatches(snapshot)) {
        this.notice("当前分集已变化，未删除镜头。", "copper");
        return;
      }
      const shot =
        this.shots.find((item) => item.id === snapshot.shotId) || null;
      let counts = null;
      try {
        const query = new URLSearchParams({ shot_id: snapshot.shotId });
        if (this.episode) query.set("episode", this.episode);
        const [imagesData, detail] = await Promise.all([
          this.api(`/api/shot/images?${query.toString()}`),
          this.api(`/api/shots/${encodeURIComponent(snapshot.shotId)}`),
        ]);
        const images = Array.isArray(imagesData && imagesData.images)
          ? imagesData.images
          : Array.isArray(imagesData)
            ? imagesData
            : [];
        const takes =
          detail && Array.isArray(detail.takes) ? detail.takes : [];
        counts = {
          imageCount: images.length,
          videoCount: takes.filter(
            (take) => take && (take.video_asset_id || take.video)
          ).length,
        };
      } catch (error) {
        this.notice(`删除前无法核对素材数量：${errorMessage(error)}`, "error");
        return;
      }
      if (!this.shotDeleteContextMatches(snapshot)) {
        this.notice("当前分集已变化，未删除镜头。", "copper");
        return;
      }
      if (this.els.shotDeleteTitle) {
        this.els.shotDeleteTitle.textContent = `删除${shotLabel(shot)}`;
      }
      if (this.els.shotDeleteSummary) {
        this.els.shotDeleteSummary.textContent = counts
          ? `图片 ${counts.imageCount} 张 · 视频 ${counts.videoCount} 条；原始素材会保留，可用撤销恢复。`
          : "原始素材会保留，可用撤销恢复。";
      }
      this.pendingDelete = {
        ...snapshot,
        label: shotLabel(shot),
      };
      if (this.els.shotDeleteDialog) {
        if (!this.els.shotDeleteDialog.open) {
          this.els.shotDeleteDialog.showModal();
        }
        if (this.els.shotDeleteCancel) this.els.shotDeleteCancel.focus();
      }
    }

    closeShotDeleteDialog() {
      if (this.els.shotDeleteDialog && this.els.shotDeleteDialog.open) {
        this.els.shotDeleteDialog.close();
      }
      this.pendingDelete = null;
    }

    async confirmShotDelete() {
      if (!this.pendingDelete) return;
      if (this.shotEditorMutationBlock()) return;
      if (this.els.shotDeleteConfirm) {
        this.els.shotDeleteConfirm.disabled = true;
      }
      try {
        await this.flushPending();
        if (this.shotEditorMutationBlock()) {
          this.closeShotDeleteDialog();
          return;
        }
        if (!this.shotDeleteContextMatches(this.pendingDelete)) {
          this.closeShotDeleteDialog();
          this.notice("当前分集已变化，未删除镜头。", "copper");
          return;
        }
        if (typeof this.options.deleteShot !== "function") return;
        const shotId = this.pendingDelete.shotId;
        await this.options.deleteShot(shotId);
        this.closeShotDeleteDialog();
        await this.loadShots();
      } catch (error) {
        this.notice(`删除镜头失败：${errorMessage(error)}`, "error");
      } finally {
        if (this.els.shotDeleteConfirm) {
          this.els.shotDeleteConfirm.disabled = false;
        }
      }
    }

    renderShotContext() {
      this.renderShotPool();
      const shot = this.activeShot;
      if (this.els.shotTitle) {
        this.els.shotTitle.textContent = shot
          ? `本镜分镜详情 ${shot.title || shot.description || `镜头 ${this.shotId}`}`
          : "本镜分镜详情 未选择镜头";
      }
      if (this.els.shotSubtitle) {
        this.els.shotSubtitle.textContent = shot
          ? ""
          : "从左侧选择镜头。";
        this.els.shotSubtitle.hidden = Boolean(shot);
      }
      if (this.els.shotState) {
        this.els.shotState.textContent = !shot
          ? "未选择"
          : shot.thumbnail_url
            ? "已定稿"
            : "未定稿";
      }
      const source = shot || {};
      const values = {
        description: shotText(source.description),
        size: shotText(source.shot_size),
        move: shotText(source.camera_move),
        duration: this.shotDurationLabel(source),
        characters: asText(source.characters),
        scene: asText(source.scene),
        narration: shotText(source.narration),
        audio: asText(source.audio_bgm),
        notes: asText(source.notes),
      };
      const fields = [
        [this.els.shotDescription, values.description],
        [this.els.shotSize, values.size],
        [this.els.shotMove, values.move],
        [this.els.shotDuration, values.duration],
        [this.els.shotCharacters, values.characters],
        [this.els.shotScene, values.scene],
        [this.els.shotNarration, values.narration],
        [this.els.shotAudio, values.audio],
        [this.els.shotNotes, values.notes],
      ];
      for (const [element, value] of fields) {
        if (!element) continue;
        const empty = !asText(value);
        element.textContent = asText(value) || "—";
        const row = element.closest(".image-shot-context-row");
        if (row) row.dataset.empty = String(empty);
      }
      const context = document.getElementById("image-shot-context");
      if (context) context.hidden = false;
      const assets =
        shot && Array.isArray(shot.public_assets) ? shot.public_assets : [];
      if (this.els.shotPublicCount) {
        this.els.shotPublicCount.textContent = String(assets.length);
      }
      if (this.els.shotPublicEmpty) {
        this.els.shotPublicEmpty.hidden = assets.length > 0;
      }
      if (this.els.shotPublicAssets) {
        clearNode(this.els.shotPublicAssets);
        for (const asset of assets) {
          const button = createElement("button", "image-shot-public");
          button.type = "button";
          button.setAttribute("data-image-public-asset", asset.id || "");
          const thumb = createElement("span", "image-shot-public-meta");
          if (asset.thumbnail_url) {
            const image = document.createElement("img");
            image.src = safeMediaUrl(asset.thumbnail_url);
            image.alt = "";
            image.loading = "lazy";
            button.append(image);
          }
          thumb.append(
            createElement("span", "", asset.name || "未命名"),
            createElement(
              "small",
              "",
              categoryLabel(asset.category)
            )
          );
          button.append(thumb);
          this.els.shotPublicAssets.append(button);
        }
      }
      const draft = shot ? latestDraftTake(shot) : null;
      const refs = draft ? this.draftReferenceList(draft) : [];
      const selectedAssetId = asText(this.selectedImageId);
      if (this.els.shotRefs) {
        this.els.shotRefs.hidden = !shot || !draft;
        const priorAdd = this.els.shotRefs.querySelector("[data-image-ref-add]");
        if (priorAdd) priorAdd.remove();
      }
      if (this.els.shotRefCount) {
        this.els.shotRefCount.textContent = String(refs.length);
      }
      if (this.els.shotRefList) {
        clearNode(this.els.shotRefList);
        for (const [index, reference] of refs.entries()) {
          const row = createElement("li", "image-shot-ref");
          const actions = createElement("span", "image-shot-ref-actions");
          const up = createElement("button", "", "↑");
          up.type = "button";
          up.setAttribute("data-image-ref-id", reference.asset_id);
          up.setAttribute("data-image-ref-move", "up");
          up.setAttribute("aria-label", "上移参考图");
          up.disabled = Boolean(this.referenceBusy) || index === 0;
          const down = createElement("button", "", "↓");
          down.type = "button";
          down.setAttribute("data-image-ref-id", reference.asset_id);
          down.setAttribute("data-image-ref-move", "down");
          down.setAttribute("aria-label", "下移参考图");
          down.disabled =
            Boolean(this.referenceBusy) || index === refs.length - 1;
          actions.append(up, down);
          const candidate =
            this.images.find(
              (image) => image.asset_id === reference.asset_id
            ) || null;
          const relativePath =
            reference.relative_path ||
            (candidate && candidate.relative_path) ||
            "";
          const candidateId = asText(candidate && candidate.asset_id);
          const thumbUrl =
            safeMediaUrl(reference.thumbnail_url) ||
            safeMediaUrl(candidate && candidate.thumbnail_url) ||
            (candidateId &&
            candidate.available &&
            candidate.asset_type !== "video"
              ? mediaUrl(candidateId)
              : "");
          const thumb = createElement("span", "image-shot-ref-thumb");
          if (thumbUrl) {
            const image = document.createElement("img");
            image.src = thumbUrl;
            image.alt = "";
            image.loading = "lazy";
            thumb.append(image);
          } else {
            thumb.textContent = "图";
          }
          row.append(
            createElement("span", "image-shot-ref-index", String(index + 1)),
            thumb,
            createElement(
              "span",
              "image-shot-ref-name",
              baseName(relativePath) ||
                reference.role ||
                reference.asset_id ||
                "参考"
            ),
            actions
          );
          this.els.shotRefList.append(row);
        }
        if (draft && refs.length === 0) {
          const row = createElement("li", "image-shot-ref");
          row.append(
            createElement("span", "image-shot-ref-index", ""),
            createElement("span", "image-shot-ref-thumb", ""),
            createElement("span", "image-shot-ref-name", "暂无草稿参考图")
          );
          this.els.shotRefList.append(row);
        }
      }
      if (this.els.shotRefs && draft) {
        const alreadyAdded = refs.some(
          (reference) => reference.asset_id === selectedAssetId
        );
        const add = createElement(
          "button",
          "image-shot-ref-add",
          "＋ 加入所选图片"
        );
        add.type = "button";
        add.setAttribute("data-image-ref-add", "true");
        add.disabled =
          Boolean(this.referenceBusy) || !selectedAssetId || alreadyAdded;
        add.title = !selectedAssetId
          ? "先在候选图中选择一张图片"
          : alreadyAdded
            ? "所选图片已在草稿参考中"
            : "把所选图片加入当前草稿参考";
        add.addEventListener("click", () =>
          this.background(() => this.addShotReference(selectedAssetId))
        );
        this.els.shotRefs.append(add);
      }
      this.renderShotEditor();
      this.syncControls();
    }

    shotEditorValueElements() {
      return [
        ["description", this.els.shotEditDescription],
        ["shot_size", this.els.shotEditSize],
        ["camera_move", this.els.shotEditMove],
        ["planned_duration", this.els.shotEditDuration],
        ["characters", this.els.shotEditCharacters],
        ["scene", this.els.shotEditScene],
        ["narration", this.els.shotEditNarration],
        ["audio_bgm", this.els.shotEditAudio],
        ["notes", this.els.shotEditNotes],
      ];
    }

    shotEditorElement(field) {
      for (const [key, element] of this.shotEditorValueElements()) {
        if (key === field) return element;
      }
      return null;
    }

    ensureShotEditorChoices() {
      const choices = this.options.storyboardChoices || {};
      const fill = (select, items) => {
        if (!select) return;
        const list = Array.isArray(items)
          ? items.map(asText).filter(Boolean)
          : [];
        if (list.length === 0) return;
        const signature = list.join("|");
        if (select.dataset.storyboardChoices === signature) return;
        const current = select.value;
        clearNode(select);
        for (const item of list) {
          const option = createElement("option", "", item);
          option.value = item;
          select.append(option);
        }
        select.dataset.storyboardChoices = signature;
        select.value = list.includes(current) ? current : list[0];
      };
      fill(this.els.shotEditSize, choices.shotSize || SHOT_SIZE_FALLBACK);
      fill(this.els.shotEditMove, choices.cameraMove || CAMERA_MOVE_FALLBACK);
    }

    shotEditorKey(project, episode, shotId) {
      return `${asText(project)}|${asText(episode)}|${asText(shotId)}`;
    }

    shotEditorContext(draft) {
      return Object.freeze({
        project: draft.project,
        episode: draft.episode,
        shotId: draft.shotId,
      });
    }

    currentShotEditorDraft() {
      if (!this.activeShot || !this.shotId) return null;
      const key = this.shotEditorKey(
        this.currentProject(),
        this.episode,
        this.shotId
      );
      return this.shotEditorDrafts.get(key) || null;
    }

    shotEditorDraftFor(shot) {
      if (!shot || !shot.id) return null;
      const project = this.currentProject();
      const episode = this.episode;
      const key = this.shotEditorKey(project, episode, shot.id);
      let draft = this.shotEditorDrafts.get(key);
      if (!draft) {
        const values = storyboardEditValues(shot);
        draft = {
          key,
          project,
          episode,
          shotId: asText(shot.id),
          values,
          baseline: Object.assign({}, values),
          timer: null,
          saving: false,
          error: "",
          savedAt: 0,
          chain: Promise.resolve(),
        };
        this.shotEditorDrafts.set(key, draft);
      } else if (
        !draft.saving &&
        draft.timer === null &&
        !storyboardEditDirty(draft)
      ) {
        const values = storyboardEditValues(shot);
        draft.values = values;
        draft.baseline = Object.assign({}, values);
        draft.error = "";
      }
      return draft;
    }

    changedShotEditorFields(draft) {
      const fields = {};
      let error = "";
      if (!draft) return { fields, error };
      for (const key of STORYBOARD_EDIT_FIELDS) {
        const value = asText(draft.values ? draft.values[key] : "");
        const baseline = asText(draft.baseline ? draft.baseline[key] : "");
        if (value === baseline) continue;
        if (key === "planned_duration") {
          const raw = value.trim();
          if (!raw) {
            fields[key] = null;
            continue;
          }
          const numeric = Number(raw);
          if (!Number.isInteger(numeric) || numeric < 1 || numeric > 3600) {
            error = "时长需为 1 到 3600 之间的整数秒";
            continue;
          }
          fields[key] = numeric;
        } else if (key === "shot_size" || key === "camera_move") {
          fields[key] = value || "空";
        } else {
          fields[key] = value;
        }
      }
      return { fields, error };
    }

    updateShotEditorStatus(draft) {
      const element = this.els.shotAutosave;
      if (!element) return;
      if (!this.activeShot || !this.shotId) {
        element.hidden = true;
        element.textContent = "自动保存";
        element.dataset.state = "idle";
        delete element.title;
        return;
      }
      element.hidden = false;
      const changed = this.changedShotEditorFields(draft);
      const dirty = storyboardEditDirty(draft);
      let text = "自动保存";
      let state = "idle";
      if (draft && draft.error) {
        text = "保存失败";
        state = "error";
        element.title = draft.error;
      } else if (draft && draft.saving) {
        text = "保存中…";
        state = "saving";
        delete element.title;
      } else if (changed.error) {
        text = "时长需为整数秒";
        state = "error";
        element.title = changed.error;
      } else if (dirty || (draft && draft.timer !== null)) {
        text = "未保存";
        state = "dirty";
        delete element.title;
      } else if (draft && draft.savedAt) {
        text = "已保存";
        state = "saved";
        delete element.title;
      } else {
        delete element.title;
      }
      element.textContent = text;
      element.dataset.state = state;
    }

    renderShotEditor() {
      const hasShot = Boolean(this.activeShot && this.shotId);
      if (!hasShot) this.shotEditorOpen = false;
      if (this.els.shotEditToggle) {
        this.els.shotEditToggle.disabled = !hasShot;
        this.els.shotEditToggle.textContent = this.shotEditorOpen
          ? "收起编辑"
          : "编辑";
        this.els.shotEditToggle.setAttribute(
          "aria-expanded",
          String(hasShot && this.shotEditorOpen)
        );
      }
      if (this.els.shotEditor) {
        this.els.shotEditor.hidden = !hasShot || !this.shotEditorOpen;
      }
      const draft = hasShot ? this.shotEditorDraftFor(this.activeShot) : null;
      if (draft) {
        this.ensureShotEditorChoices();
        for (const [field, element] of this.shotEditorValueElements()) {
          if (!element || element === document.activeElement) continue;
          const value = asText(draft.values[field]);
          if (element.value !== value) element.value = value;
        }
      }
      this.updateShotEditorStatus(draft);
    }

    shotEditorInput(field, value) {
      if (!STORYBOARD_EDIT_FIELDS.includes(field)) return;
      if (!this.activeShot || !this.shotId) return;
      const draft = this.shotEditorDraftFor(this.activeShot);
      if (!draft) return;
      draft.values[field] = asText(value);
      draft.error = "";
      this.scheduleShotEditorSave(draft);
      this.updateShotEditorStatus(draft);
    }

    scheduleShotEditorSave(draft) {
      if (!draft) return;
      if (draft.timer !== null) window.clearTimeout(draft.timer);
      draft.timer = window.setTimeout(() => {
        draft.timer = null;
        this.background(() => this.flushShotEditor(draft));
      }, STORYBOARD_EDIT_DELAY);
      this.updateShotEditorStatus(draft);
    }

    async flushShotEditor(target) {
      const draft =
        target ||
        (this.activeShot ? this.shotEditorDraftFor(this.activeShot) : null);
      if (!draft) return true;
      if (draft.timer !== null) {
        window.clearTimeout(draft.timer);
        draft.timer = null;
      }
      const task = () => this.saveShotEditorDraft(draft);
      draft.chain = draft.chain.then(task, task);
      return draft.chain;
    }

    shotEditorMutationBlock() {
      for (const draft of this.shotEditorDrafts.values()) {
        if (!draft) continue;
        if (draft.error || this.changedShotEditorFields(draft).error) {
          this.notice("分镜字段存在未保存的修改，请先处理。", "error");
          return true;
        }
      }
      return false;
    }

    shotEditorFieldSnapshot(draft, fields) {
      const values = {};
      for (const key of Object.keys(fields || {})) {
        values[key] = asText(draft && draft.values ? draft.values[key] : "");
      }
      return values;
    }

    async saveShotEditorDraft(draft) {
      const changed = this.changedShotEditorFields(draft);
      if (changed.error) {
        draft.error = changed.error;
        this.updateShotEditorStatus(draft);
        return false;
      }
      if (Object.keys(changed.fields).length === 0) {
        draft.error = "";
        this.updateShotEditorStatus(draft);
        return true;
      }
      if (typeof this.options.saveStoryboardFields !== "function") {
        draft.error = "分镜自动保存不可用";
        this.updateShotEditorStatus(draft);
        this.notice(draft.error, "error");
        return false;
      }
      const context = this.shotEditorContext(draft);
      const project = this.contextKey();
      if (
        (project && asText(draft.project) !== project) ||
        asText(draft.episode) !== this.episode
      ) {
        draft.error = "当前项目或分集已变化，未保存";
        this.updateShotEditorStatus(draft);
        this.notice(draft.error, "copper");
        return false;
      }
      const sentValues = this.shotEditorFieldSnapshot(draft, changed.fields);
      draft.saving = true;
      draft.error = "";
      this.updateShotEditorStatus(draft);
      try {
        const saved = await this.options.saveStoryboardFields(
          draft.shotId,
          changed.fields,
          context
        );
        this.applyShotEditorSaved(draft, changed.fields, saved, sentValues);
        draft.savedAt = Date.now();
        draft.error = "";
        return true;
      } catch (error) {
        draft.error = errorMessage(error);
        this.notice(`分镜字段保存失败：${draft.error}`, "error");
        return false;
      } finally {
        draft.saving = false;
        this.updateShotEditorStatus(draft);
      }
    }

    applyShotEditorSaved(draft, sent, saved, sentValues) {
      if (!draft) return;
      const activeDraft = this.currentShotEditorDraft();
      const normalized =
        saved && typeof saved === "object" && asText(saved.id)
          ? storyboardEditValues(saved)
          : null;
      for (const key of Object.keys(sent)) {
        const requestValue =
          sentValues && Object.prototype.hasOwnProperty.call(sentValues, key)
            ? asText(sentValues[key])
            : asText(sent[key]);
        const savedValue = normalized
          ? asText(normalized[key])
          : requestValue;
        draft.baseline[key] = savedValue;
        if (asText(draft.values[key]) !== requestValue) continue;
        draft.values[key] = savedValue;
        if (activeDraft === draft) {
          const element = this.shotEditorElement(key);
          if (
            element &&
            element !== document.activeElement &&
            element.value !== savedValue
          ) {
            element.value = savedValue;
          }
        }
      }
      if (normalized) {
        for (const item of [this.activeShot, ...this.shots]) {
          if (!item || item.id !== draft.shotId) continue;
          for (const key of STORYBOARD_EDIT_FIELDS) {
            item[key] = normalized[key];
          }
        }
      }
      if (this.activeShot && this.activeShot.id === draft.shotId) {
        this.renderShotContext();
      }
      this.updateShotEditorStatus(this.currentShotEditorDraft());
    }

    async flushAllShotEditors() {
      const chains = [];
      for (const draft of this.shotEditorDrafts.values()) {
        if (!draft) continue;
        if (draft.timer !== null) {
          window.clearTimeout(draft.timer);
          draft.timer = null;
        }
        if (!storyboardEditDirty(draft) && !draft.saving) continue;
        chains.push(this.flushShotEditor(draft));
      }
      if (chains.length > 0) await Promise.all(chains);
      this.updateShotEditorStatus(this.currentShotEditorDraft());
    }

    async toggleShotEditor() {
      if (!this.activeShot || !this.shotId) return;
      if (this.shotEditorOpen) {
        await this.flushShotEditor();
        const draft = this.shotEditorDraftFor(this.activeShot);
        if (
          !draft ||
          (!storyboardEditDirty(draft) && !draft.saving && !draft.error)
        ) {
          this.shotEditorOpen = false;
        }
      } else {
        this.shotEditorOpen = true;
      }
      this.renderShotContext();
    }

    async finishShotEditor() {
      if (!this.activeShot || !this.shotId) return;
      await this.flushShotEditor();
      const draft = this.shotEditorDraftFor(this.activeShot);
      if (
        !draft ||
        (!storyboardEditDirty(draft) && !draft.saving && !draft.error)
      ) {
        this.shotEditorOpen = false;
      }
      this.renderShotContext();
    }

    draftReferenceList(draft) {
      const references =
        draft && Array.isArray(draft.references) ? draft.references : [];
      return references
        .filter((reference) => reference && asText(reference.asset_id))
        .map((reference) => ({
          asset_id: asText(reference.asset_id),
          role: asText(reference.role) || "参考",
          relative_path: asText(reference.relative_path),
          thumbnail_url: safeMediaUrl(reference.thumbnail_url),
        }));
    }

    async moveShotReference(assetId, direction) {
      if (this.referenceBusy) return;
      const shotId = this.shotId;
      const draft = this.activeShot ? latestDraftTake(this.activeShot) : null;
      if (!shotId || !draft) return;
      const refs = this.draftReferenceList(draft);
      const index = refs.findIndex(
        (reference) => reference.asset_id === assetId
      );
      if (index < 0) return;
      const step = direction === "up" ? -1 : direction === "down" ? 1 : 0;
      const target = index + step;
      if (!step || target < 0 || target >= refs.length) return;
      const ordered = refs.slice();
      [ordered[index], ordered[target]] = [ordered[target], ordered[index]];
      await this.persistDraftReferences(shotId, draft.id, ordered);
    }

    async addShotReference(assetId) {
      if (this.referenceBusy) return;
      const id = asText(assetId);
      const shotId = this.shotId;
      const draft = this.activeShot ? latestDraftTake(this.activeShot) : null;
      if (!id || !shotId || !draft) return;
      const refs = this.draftReferenceList(draft);
      if (refs.some((reference) => reference.asset_id === id)) return;
      refs.push({ asset_id: id, role: "参考" });
      await this.persistDraftReferences(shotId, draft.id, refs);
    }

    async persistDraftReferences(shotId, takeId, references) {
      if (this.referenceBusy) return;
      const epoch = this.epoch;
      this.referenceBusy = true;
      this.renderShotContext();
      try {
        const saved = await this.api("/api/draft", {
          method: "POST",
          body: {
            shot_id: shotId,
            take_id: takeId,
            references: references.map((reference) => ({
              asset_id: reference.asset_id,
              role: reference.role || "参考",
            })),
          },
        });
        if (this.shotId !== shotId || this.epoch !== epoch || !this.activeShot) {
          return;
        }
        if (saved && saved.id) {
          const shot = this.activeShot;
          const takes = Array.isArray(shot.takes) ? shot.takes.slice() : [];
          const index = takes.findIndex((take) => take && take.id === saved.id);
          if (index >= 0) takes[index] = saved;
          else takes.push(saved);
          this.activeShot = Object.assign({}, shot, { takes });
          this.notice("草稿参考图已更新。", "ok");
        } else {
          await this.refreshShotContext();
        }
      } catch (error) {
        if (this.shotId === shotId && this.epoch === epoch) {
          this.notice(`草稿参考图保存失败：${errorMessage(error)}`, "error");
        }
      } finally {
        this.referenceBusy = false;
        this.renderShotContext();
      }
    }

    poolContextKey() {
      return [this.mode, this.currentProject(), this.episode, this.shotId].join(
        "|"
      );
    }

    async loadShotPool() {
      const shotId = this.shotId;
      const episode = this.episode;
      if (this.mode !== "shot" || !shotId) {
        this.shotPoolAssets = [];
        this.shotPoolSelectedIds = [];
        this.shotPoolContext = "";
        this.renderShotPool();
        return;
      }
      const epoch = this.epoch;
      const project = this.currentProject();
      const mode = this.mode;
      const seq = (this.shotPoolSeq += 1);
      const context = this.poolContextKey();
      try {
        const query = new URLSearchParams({ shot_id: shotId, episode });
        const data = await this.api(
          `/api/shot/public-assets?${query.toString()}`
        );
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          mode !== this.mode ||
          shotId !== this.shotId ||
          episode !== this.episode ||
          seq !== this.shotPoolSeq
        ) {
          return;
        }
        const payload = data && typeof data === "object" ? data : {};
        const items = Array.isArray(payload.assets) ? payload.assets : [];
        this.shotPoolAssets = items
          .map((item) => {
            const source = item && typeof item === "object" ? item : {};
            const category = asText(source.category);
            return {
              id: asText(source.asset_id) || asText(source.id),
              category: CATEGORIES.includes(category) ? category : "",
              name: asText(source.name),
              thumbnail_url: source.thumbnail_available
                ? safeMediaUrl(source.thumbnail_url)
                : "",
              recommended: Boolean(
                source.recommended ||
                  source.is_recommended ||
                  source.recommendation
              ),
            };
          })
          .filter((asset) => asset.id);
        this.shotPoolSelectedIds = Array.isArray(payload.selected_ids)
          ? payload.selected_ids.map(asText).filter(Boolean)
          : [];
        this.shotPoolContext = context;
        this.renderShotPool();
      } catch (error) {
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          mode !== this.mode ||
          shotId !== this.shotId ||
          episode !== this.episode
        ) {
          return;
        }
        this.shotPoolAssets = [];
        this.shotPoolSelectedIds = [];
        this.shotPoolContext = context;
        this.renderShotPool();
        this.notice(`公共素材池载入失败：${errorMessage(error)}`, "error");
      }
    }

    async toggleShotPoolAsset(assetId) {
      const id = asText(assetId);
      if (!id || this.shotPoolBusy) return;
      const shotId = this.shotId;
      const episode = this.episode;
      if (this.mode !== "shot" || !shotId) return;
      const epoch = this.epoch;
      const project = this.currentProject();
      const mode = this.mode;
      const next = this.shotPoolSelectedIds.slice();
      const index = next.indexOf(id);
      if (index >= 0) next.splice(index, 1);
      else next.push(id);
      this.shotPoolSeq += 1;
      this.shotPoolBusy = true;
      this.renderShotPool();
      try {
        const data = await this.api("/api/shot/public-assets", {
          method: "POST",
          body: { shot_id: shotId, episode, public_asset_ids: next },
        });
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          mode !== this.mode ||
          shotId !== this.shotId ||
          episode !== this.episode
        ) {
          return;
        }
        const payload = data && typeof data === "object" ? data : {};
        this.shotPoolSelectedIds = Array.isArray(payload.selected_ids)
          ? payload.selected_ids.map(asText).filter(Boolean)
          : next;
        this.shotPoolContext = this.poolContextKey();
        this.renderShotPool();
      } catch (error) {
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          mode !== this.mode ||
          shotId !== this.shotId ||
          episode !== this.episode
        ) {
          return;
        }
        this.notice(`公共素材更新失败：${errorMessage(error)}`, "error");
      } finally {
        if (
          epoch === this.epoch &&
          project === this.contextKey() &&
          mode === this.mode &&
          shotId === this.shotId &&
          episode === this.episode
        ) {
          this.shotPoolBusy = false;
          this.renderShotPool();
        }
      }
    }

    renderShotPool() {
      const items = this.els.shotPoolItems;
      if (!items) return;
      const shotReady = this.mode === "shot" && Boolean(this.shotId);
      const stale = !shotReady || this.shotPoolContext !== this.poolContextKey();
      const visible = stale
        ? []
        : this.shotPoolAssets.filter(
            (asset) =>
              this.shotPoolCategory === "all" ||
              asset.category === this.shotPoolCategory
          );
      if (this.els.shotPoolFilter) {
        for (const button of this.els.shotPoolFilter.querySelectorAll(
          "[data-image-pool-category]"
        )) {
          button.setAttribute(
            "aria-pressed",
            String(
              (button.getAttribute("data-image-pool-category") || "all") ===
                this.shotPoolCategory
            )
          );
        }
      }
      const selected = new Set(this.shotPoolSelectedIds);
      const selectedCount = stale
        ? 0
        : this.shotPoolAssets.filter((asset) => selected.has(asset.id))
            .length;
      const totalCount = stale ? 0 : this.shotPoolAssets.length;
      if (this.els.shotPoolCount) {
        this.els.shotPoolCount.textContent =
          `已选 ${selectedCount} / 共 ${totalCount}`;
      }
      if (this.els.shotPoolEmpty) {
        this.els.shotPoolEmpty.hidden = visible.length > 0;
        this.els.shotPoolEmpty.textContent = !shotReady
          ? "请选择镜头。"
          : stale
            ? "载入公共素材…"
            : this.shotPoolAssets.length > 0
              ? "该类别暂无素材。"
              : "暂无公共素材。";
      }
      clearNode(items);
      for (const asset of visible) {
        const row = createElement("li", "image-shot-pool-item");
        const button = createElement("button", "image-shot-pool-pick");
        button.type = "button";
        button.setAttribute("data-image-pool-id", asset.id);
        const badge = selected.has(asset.id);
        button.setAttribute("aria-pressed", String(badge));
        button.disabled = this.shotPoolBusy;
        button.setAttribute(
          "aria-label",
          `${asset.name || "未命名"} · ${categoryLabel(asset.category)}`
        );
        const thumb = createElement("span", "image-shot-pool-thumb");
        if (asset.thumbnail_url) {
          const image = document.createElement("img");
          image.src = asset.thumbnail_url;
          image.alt = "";
          image.loading = "lazy";
          thumb.append(image);
        } else {
          thumb.append(
            createElement("span", "image-shot-pool-thumb-empty", "无图")
          );
        }
        const meta = createElement("span", "image-shot-pool-meta");
        meta.append(
          createElement("span", "image-shot-pool-name", asset.name || "未命名")
        );
        if (asset.recommended) {
          meta.append(createElement("span", "image-shot-pool-badge", "推荐"));
        }
        if (selected.has(asset.id)) {
          meta.append(createElement("span", "image-shot-pool-badge", "已选"));
        }
        button.append(thumb, meta);
        row.append(button);
        items.append(row);
      }
    }

    async loadShotImages() {
      const shotId = this.shotId;
      if (!shotId) return;
      this.background(() => this.loadShotPool());
      const epoch = this.epoch;
      const project = this.currentProject();
      const seq = (this.shotImagesSeq += 1);
      this.setStageStatus("载入镜头图片…", "loading");
      try {
        const query = new URLSearchParams({ shot_id: shotId });
        if (this.episode) query.set("episode", this.episode);
        const data = await this.api(`/api/shot/images?${query.toString()}`);
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          shotId !== this.shotId ||
          seq !== this.shotImagesSeq
        ) {
          return;
        }
        const payload = data && typeof data === "object" ? data : {};
        const items = Array.isArray(payload.images)
          ? payload.images
          : Array.isArray(data)
            ? data
            : [];
        this.images = items
          .map(normalizeImage)
          .filter((image) => image.asset_id && image.asset_type !== "video");
        this.loadedShotId = shotId;
        this.selectedImageId =
          asText(payload.selected_asset_id) ||
          (this.images.find((image) => image.is_selected) || {}).asset_id ||
          (this.images[0] || {}).asset_id ||
          "";
        this.renderCandidates();
        this.renderDetails(true);
        this.renderShotContext();
        await this.loadTasks();
        this.setStageStatus(
          this.images.length > 0
            ? ""
            : "暂无图片；可上传或导入。",
          this.images.length > 0 ? "ready" : ""
        );
      } catch (error) {
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          shotId !== this.shotId
        ) {
          return;
        }
        this.setStageStatus("镜头图片载入失败", "error");
        this.notice(`镜头图片载入失败：${errorMessage(error)}`, "error");
      }
    }

    async openPublicAsset(assetId) {
      const id = asText(assetId);
      if (!id) return;
      await this.switchTab("public");
      if (!this.assets.some((asset) => asset.id === id)) {
        await this.loadAssets();
      }
      await this.switchOwner(id);
    }

    resetForProject(project) {
      this.projectKey = project;
      this.requestEpoch();
      this.ownerSeq += 1;
      this.assetsSeq += 1;
      this.galleryCountsSeq += 1;
      this.imagesSeq += 1;
      this.inboxSeq += 1;
      if (this.ownerTimer !== null) {
        window.clearTimeout(this.ownerTimer);
        this.ownerTimer = null;
      }
      for (const timer of this.metadataTimers.values()) {
        window.clearTimeout(timer);
      }
      this.metadataTimers.clear();
      this.metadataDrafts.clear();
      this.metadataSeq.clear();
      this.metadataPending.clear();
      this.metadataStates.clear();
      if (this.shotEditorDrafts) {
        for (const draft of this.shotEditorDrafts.values()) {
          if (draft && draft.timer !== null) window.clearTimeout(draft.timer);
        }
        this.shotEditorDrafts.clear();
      }
      this.shotEditorOpen = false;
      this.ownerDirty = false;
      this.ownerPending = null;
      this.ownerSaveSeq = 0;
      this.assets = [];
      this.ownerId = "";
      this.owner = null;
      this.images = [];
      this.selectedImageId = "";
      this.inbox = [];
      this.category = "character";
      this.tasks = [];
      this.tasksSeq += 1;
      this.tasksContext = null;
      this.taskStripOpen = false;
      this.taskBusy = false;
      this.generationBusy = false;
      this.taskActionBusy.clear();
      this.publicOwnerSnapshot = "";
      this.mode = "public";
      this.episode = "";
      this.shots = [];
      this.activeShot = null;
      this.shotId = "";
      this.shotSeq = 0;
      this.shotImagesSeq = 0;
      this.loadedShotId = "";
      this.shotPoolAssets = [];
      this.shotPoolSelectedIds = [];
      this.shotPoolCategory = "all";
      this.shotPoolSeq += 1;
      this.shotPoolBusy = false;
      this.shotPoolContext = "";
      this.createBusy = false;
      this.extractBusy = false;
      this.uploadBusy = false;
      this.inboxBusy = false;
      this.selectBusy = false;
      this.render();
    }

    async loadAssets(options) {
      const settings = options || {};
      const epoch = this.epoch;
      const project = this.currentProject();
      const seq = (this.assetsSeq += 1);
      this.setPublicStatus("载入中…", "loading");
      try {
        const data = await this.api("/api/public-assets");
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          seq !== this.assetsSeq
        ) {
          return;
        }
        const items = data && Array.isArray(data.assets) ? data.assets : [];
        const previous = new Map(this.assets.map((asset) => [asset.id, asset]));
        this.assets = items
          .map(normalizeAsset)
          .filter((asset) => asset.id)
          .map((asset) => {
            const prev = previous.get(asset.id);
            if (prev && this.ownerId === asset.id && this.ownerDirty) {
              asset.description = prev.description;
            }
            return asset;
          });
        if (this.ownerId) {
          const current = this.assets.find(
            (asset) => asset.id === this.ownerId
          );
          if (current) {
            this.owner = current;
          } else {
            this.clearOwner();
          }
        }
        this.renderAssets();
        this.renderOwner();
        this.setPublicStatus(`${this.assets.length} 项`, "ready");
        const selectId = asText(settings.selectId);
        if (selectId && this.assets.some((asset) => asset.id === selectId)) {
          await this.switchOwner(selectId, { skipFlush: true });
        } else if (!this.ownerId && settings.selectFirst) {
          const visible = this.filteredAssets();
          if (visible.length > 0) {
            await this.switchOwner(visible[0].id, { skipFlush: true });
          }
        }
      } catch (error) {
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          seq !== this.assetsSeq
        ) {
          return;
        }
        this.setPublicStatus("载入失败", "error");
        this.notice(`公共资产载入失败：${errorMessage(error)}`, "error");
      }
    }

    renderAssets() {
      const filter = this.els.assetFilter;
      if (filter) {
        for (const badge of filter.querySelectorAll(
          "[data-image-category-count]"
        )) {
          const category =
            badge.getAttribute("data-image-category-count") || "all";
          const count =
            category === "all"
              ? this.assets.length
              : this.assets.filter((asset) => asset.category === category)
                  .length;
          badge.textContent = String(count);
        }
      }
      if (this.mode === "shot") {
        this.renderShots();
        return;
      }
      const grid = this.els.galleryGrid;
      if (!grid) return;
      const visible = this.filteredAssets();
      if (this.els.galleryEmpty) {
        this.els.galleryEmpty.hidden = visible.length > 0;
        this.els.galleryEmpty.textContent =
          this.assets.length > 0 ? "该类别暂无资产。" : "暂无公共资产。";
      }
      if (this.els.galleryCount) {
        this.els.galleryCount.textContent = String(visible.length);
      }
      clearNode(grid);
      if (this.category !== "all") {
        const create = createElement(
          "button",
          "image-gallery-card image-gallery-create"
        );
        create.type = "button";
        create.setAttribute("data-image-create", "true");
        create.setAttribute(
          "aria-label",
          `新建${categoryLabel(this.category)}`
        );
        create.append(
          createElement(
            "span",
            "image-gallery-thumb image-gallery-create-thumb",
            "＋"
          ),
          createElement(
            "span",
            "image-gallery-create-label",
            `新建${categoryLabel(this.category)}`
          )
        );
        grid.append(create);
      }
      const countNodes = new Map();
      for (const asset of visible) {
        const card = createElement("button", "image-gallery-card");
        card.type = "button";
        card.setAttribute("data-image-gallery-id", asset.id);
        card.setAttribute("aria-pressed", String(asset.id === this.ownerId));
        card.setAttribute(
          "aria-label",
          `${asset.name || "未命名"} · ${categoryLabel(asset.category)}`
        );
        const thumb = createElement("span", "image-gallery-thumb");
        const thumbnail = safeMediaUrl(asset.thumbnail_url);
        if (thumbnail) {
          const image = document.createElement("img");
          image.src = thumbnail;
          image.alt = "";
          image.loading = "lazy";
          thumb.append(image);
        } else {
          thumb.append(
            createElement("span", "image-gallery-thumb-empty", "无图")
          );
        }
        const counts = createElement("span", "image-gallery-counts");
        const candidates = createElement(
          "span",
          "image-gallery-candidates",
          "候选 —"
        );
        const pending = createElement(
          "span",
          "image-gallery-pending",
          "待出图 —"
        );
        counts.append(
          createElement("span", "", categoryLabel(asset.category)),
          createElement(
            "span",
            "",
            asset.selected_asset_id ? "已定稿" : "未定稿"
          ),
          candidates,
          pending
        );
        countNodes.set(asset.id, { candidates, pending });
        card.append(
          thumb,
          createElement("span", "image-gallery-name", asset.name || "未命名"),
          createElement(
            "span",
            "image-gallery-description",
            asset.description || "暂无描述"
          ),
          counts
        );
        grid.append(card);
      }
      this.markAssetSelection();
      if (visible.length > 0) {
        this.background(() => this.loadGalleryCounts(visible, countNodes));
      }
    }

    async loadGalleryCounts(visible, nodes) {
      if (
        !this.mounted ||
        this.mode !== "public" ||
        this.view !== "gallery" ||
        !this.els.galleryGrid ||
        !nodes ||
        nodes.size === 0
      ) {
        return;
      }
      const epoch = this.epoch;
      const project = this.currentProject();
      const seq = (this.galleryCountsSeq += 1);
      const ids = visible
        .map((asset) => asText(asset && asset.id))
        .filter(Boolean);
      if (ids.length === 0) return;
      const current = () =>
        epoch === this.epoch &&
        project === this.contextKey() &&
        seq === this.galleryCountsSeq &&
        this.mode === "public" &&
        this.view === "gallery";
      const setText = (assetId, key, text) => {
        if (!current()) return;
        const entry = nodes.get(assetId);
        if (entry && entry[key]) entry[key].textContent = text;
      };
      const setCandidates = (assetId, count) => {
        setText(
          assetId,
          "candidates",
          Number.isFinite(count) ? `${count} 张候选` : "候选 —"
        );
      };
      const setPending = (assetId, count) => {
        setText(assetId, "pending", `${count} 个待出图`);
      };
      const candidateIds = ids.slice();
      const candidateWorker = async () => {
        while (candidateIds.length > 0) {
          const assetId = candidateIds.shift();
          if (!assetId || !current()) return;
          try {
            const data = await this.api(
              `/api/public-assets/images?id=${encodeURIComponent(assetId)}`
            );
            if (!current()) return;
            const images =
              data && Array.isArray(data.images) ? data.images : [];
            setCandidates(
              assetId,
              images.filter(
                (image) =>
                  image &&
                  typeof image === "object" &&
                  asText(image.asset_type || "image") !== "video"
              ).length
            );
          } catch (error) {
            setCandidates(assetId, NaN);
          }
        }
      };
      const workers = [];
      for (let index = 0; index < Math.min(3, candidateIds.length); index += 1) {
        workers.push(candidateWorker());
      }
      const pending = this.loadPendingPublicTaskCounts(ids, setPending, current);
      await Promise.all(workers.concat([pending]));
    }

    async loadPendingPublicTaskCounts(ids, setPending, current) {
      const query = new URLSearchParams();
      query.set("target_type", "public_asset");
      query.set("status", "pending");
      const key = this.currentProject();
      if (key) query.set("context_key", key);
      try {
        const data = await this.api(
          `/api/generation-tasks?${query.toString()}`
        );
        if (!current()) return;
        const payload = data && typeof data === "object" ? data : {};
        const items = Array.isArray(payload.tasks)
          ? payload.tasks
          : Array.isArray(payload.items)
            ? payload.items
            : Array.isArray(data)
              ? data
              : [];
        const counts = new Map();
        for (const task of items) {
          if (!task || typeof task !== "object") continue;
          const target = asText(task.target_id || task.asset_id);
          const targetType = asText(task.target_type);
          if (!target || (targetType && targetType !== "public_asset")) {
            continue;
          }
          counts.set(target, (counts.get(target) || 0) + 1);
        }
        for (const assetId of ids) {
          setPending(assetId, counts.get(assetId) || 0);
        }
      } catch (error) {
        if (!current()) return;
        for (const assetId of ids) setPending(assetId, 0);
      }
    }

    markAssetSelection() {
      const grid = this.els.galleryGrid;
      if (!grid) return;
      for (const card of grid.querySelectorAll("[data-image-gallery-id]")) {
        card.setAttribute(
          "aria-pressed",
          String(card.getAttribute("data-image-gallery-id") === this.ownerId)
        );
      }
    }

    updateAssetEntry() {
      if (!this.owner) return;
      const entry = this.assets.find((asset) => asset.id === this.owner.id);
      if (!entry) return;
      entry.name = this.owner.name;
      entry.category = this.owner.category;
      entry.selected_asset_id = this.owner.selected_asset_id;
      entry.thumbnail_url = this.owner.thumbnail_url;
      if (!this.ownerDirty) {
        entry.description = this.owner.description;
        entry.template = normalizeTemplate(this.owner.template);
        entry.legacy_description = this.owner.legacy_description;
        entry.structured = this.owner.structured;
      }
    }

    async switchOwner(id, options) {
      const settings = options || {};
      const asset = this.assets.find((item) => item.id === id);
      if (!asset) return;
      if (id === this.ownerId && !settings.skipFlush) return;
      if (!settings.skipFlush) await this.flushPending();
      const switched = id !== this.ownerId;
      const previous = this.owner;
      this.ownerId = id;
      this.owner = Object.assign({}, asset, {
        description: switched ? asset.description : (previous ? previous.description : asset.description),
        template: normalizeTemplate(
          switched
            ? asset.template
            : previous
              ? previous.template
              : asset.template
        ),
        legacy_description: switched
          ? asset.legacy_description
          : previous
            ? previous.legacy_description
            : asset.legacy_description,
      });
      const assetLegacy =
        Boolean(asText(this.owner.legacy_description)) ||
        (!this.owner.structured &&
          Boolean(asText(this.owner.description)));
      this.ownerLegacy = switched ? assetLegacy : this.ownerLegacy || assetLegacy;
      if (switched) {
        this.ownerSeq += 1;
        this.ownerDirty = false;
        this.ownerPending = null;
        this.ownerSaveSeq = 0;
        if (this.ownerTimer !== null) {
          window.clearTimeout(this.ownerTimer);
          this.ownerTimer = null;
        }
        for (const timer of this.metadataTimers.values()) {
          window.clearTimeout(timer);
        }
        this.metadataTimers.clear();
        this.metadataDrafts.clear();
        this.metadataStates.clear();
        this.metadataPending.clear();
        this.metadataSeq.clear();
        this.images = [];
        this.selectedImageId = "";
      }
      this.renderOwner();
      this.renderCandidates();
      this.renderDetails(true);
      this.renderInbox();
      this.markAssetSelection();
      await this.loadOwnerImages();
    }

    clearOwner() {
      this.ownerId = "";
      this.owner = null;
      this.ownerSeq += 1;
      this.ownerDirty = false;
      this.ownerLegacy = false;
      this.ownerPending = null;
      this.ownerSaveSeq += 1;
      if (this.ownerTimer !== null) {
        window.clearTimeout(this.ownerTimer);
        this.ownerTimer = null;
      }
      this.images = [];
      this.selectedImageId = "";
      this.metadataDrafts.clear();
      this.metadataStates.clear();
      this.metadataPending.clear();
      this.metadataSeq.clear();
      this.renderOwner();
      this.renderCandidates();
      this.renderDetails(true);
      this.renderInbox();
      this.markAssetSelection();
    }

    ownerHasLegacy() {
      return Boolean(this.owner && this.ownerLegacy);
    }

    renderOwner() {
      const name = this.els.ownerName;
      const status = this.els.ownerStatus;
      const state = this.els.ownerState;
      const description = this.els.ownerDescription;
      if (!name || !status || !state) return;
      if (!this.owner) {
        name.textContent = "未选择素材";
        status.textContent = "从左侧选择公共资产。";
        state.textContent = "未选择";
        if (description && document.activeElement !== description) {
          description.value = "";
        }
        if (this.els.ownerDescriptionField) {
          this.els.ownerDescriptionField.hidden = true;
        }
        this.renderOwnerTemplateFields();
        this.syncControls();
        return;
      }
      name.textContent = this.owner.name || "未命名素材";
      status.textContent =
        `${categoryLabel(this.owner.category)} · ` +
        `${this.images.length} 张图片`;
      if (this.ownerDirty) {
        state.textContent = "未保存";
        state.dataset.state = "dirty";
      } else if (this.ownerPending) {
        state.textContent = "保存中…";
        state.dataset.state = "saving";
      } else {
        state.textContent = "已保存";
        state.dataset.state = "saved";
      }
      const hasLegacy = this.ownerHasLegacy();
      if (this.els.ownerDescriptionField) {
        this.els.ownerDescriptionField.hidden = !hasLegacy;
      }
      if (
        description &&
        hasLegacy &&
        document.activeElement !== description &&
        !this.ownerDirty &&
        !this.ownerPending
      ) {
        const value =
          asText(this.owner.legacy_description) ||
          asText(this.owner.description);
        if (description.value !== value) description.value = value;
      }
      this.renderOwnerTemplateFields();
      this.syncControls();
    }

    renderOwnerTemplateFields() {
      const container = this.els.ownerFields;
      if (!container) return;
      if (!this.owner) {
        clearNode(container);
        container.hidden = true;
        return;
      }
      container.hidden = false;
      const fields = this.assetTemplateFields(this.owner.category);
      const keys = fields.map(([key]) => key);
      const inputs = Array.from(
        container.querySelectorAll("[data-image-owner-field]")
      );
      const rebuild =
        inputs.length !== keys.length ||
        inputs.some(
          (input, index) =>
            input.getAttribute("data-image-owner-field") !== keys[index]
        );
      if (rebuild) {
        clearNode(container);
        for (const [key, label] of fields) {
          const field = createElement("label", "field compact");
          field.append(createElement("span", "", label));
          const input = createElement("input");
          input.type = "text";
          input.maxLength = 10000;
          input.autocomplete = "off";
          input.setAttribute("data-image-owner-field", key);
          input.setAttribute(
            "aria-label",
            `${categoryLabel(this.owner.category)}${label}`
          );
          input.value = asText(
            this.owner.template ? this.owner.template[key] : ""
          );
          field.append(input);
          container.append(field);
        }
        return;
      }
      for (let index = 0; index < keys.length; index += 1) {
        const input = inputs[index];
        if (document.activeElement === input) continue;
        const value = asText(
          this.owner.template ? this.owner.template[keys[index]] : ""
        );
        if (input.value !== value) input.value = value;
      }
    }

    async loadOwnerImages() {
      const ownerId = this.ownerId;
      if (!ownerId) return;
      const epoch = this.epoch;
      const project = this.currentProject();
      const ownerSeq = this.ownerSeq;
      const seq = (this.imagesSeq += 1);
      this.setStageStatus("载入图片…", "loading");
      try {
        const data = await this.api(
          `/api/public-assets/images?id=${encodeURIComponent(ownerId)}`
        );
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          ownerSeq !== this.ownerSeq ||
          this.ownerId !== ownerId ||
          seq !== this.imagesSeq
        ) {
          return;
        }
        if (!data || typeof data !== "object") return;
        const previous = this.owner;
        this.owner = normalizeAsset(data);
        if (previous && this.ownerDirty) {
          this.owner.description = previous.description;
          this.owner.template = normalizeTemplate(previous.template);
          this.owner.legacy_description = previous.legacy_description;
        } else {
          this.ownerLegacy =
            Boolean(asText(this.owner.legacy_description)) ||
            (!this.owner.structured &&
              Boolean(asText(this.owner.description)));
        }
        this.images = (Array.isArray(data.images) ? data.images : [])
          .map(normalizeImage)
          .filter((image) => image.asset_id && image.asset_type !== "video");
        for (const id of Array.from(this.metadataDrafts.keys())) {
          if (!this.images.some((image) => image.asset_id === id)) {
            this.metadataDrafts.delete(id);
          }
        }
        this.updateAssetEntry();
        this.renderOwner();
        this.renderCandidates();
        if (
          !this.selectedImageId ||
          !this.images.some(
            (image) => image.asset_id === this.selectedImageId
          )
        ) {
          const target =
            this.images.find((image) => image.is_selected) ||
            this.images[0] ||
            null;
          this.selectedImageId = target ? target.asset_id : "";
        }
        this.renderDetails(true);
        await this.loadTasks();
        this.setStageStatus(
          this.images.length > 0
            ? ""
            : "暂无图片；可上传或导入。",
          this.images.length > 0 ? "ready" : ""
        );
      } catch (error) {
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          ownerSeq !== this.ownerSeq ||
          this.ownerId !== ownerId
        ) {
          return;
        }
        this.setStageStatus("图片载入失败", "error");
        this.notice(`素材图片载入失败：${errorMessage(error)}`, "error");
      }
    }

    renderCandidates() {
      const grid = this.els.candidateGrid;
      if (!grid) return;
      clearNode(grid);
      if (this.els.candidateCount) {
        this.els.candidateCount.textContent = String(this.images.length);
      }
      if (this.els.candidateEmpty) {
        this.els.candidateEmpty.hidden = this.images.length > 0;
        this.els.candidateEmpty.textContent =
          this.mode === "shot"
            ? this.shotId
              ? "暂无图片；可上传或导入。"
              : "选择镜头后显示图片。"
            : this.ownerId
              ? "暂无图片；可上传或导入。"
              : "选择素材后显示图片。";
      }
      for (const image of this.images) {
        const card = createElement("article", "image-candidate");
        card.setAttribute("data-image-candidate-id", image.asset_id);
        if (image.asset_id === this.selectedImageId) {
          card.dataset.selected = "true";
        }
        if (image.is_selected) {
          card.dataset.final = "true";
        }
        const pick = createElement("button", "image-candidate-pick");
        pick.type = "button";
        pick.setAttribute("data-image-candidate-id", image.asset_id);
        const thumb = createElement("span", "image-candidate-thumb");
        const source = this.imageSource(image);
        if (source) {
          const picture = document.createElement("img");
          picture.src = source;
          picture.alt = "";
          picture.loading = "lazy";
          thumb.append(picture);
        } else {
          thumb.append(createElement("span", "image-candidate-missing", "不可用"));
        }
        if (image.is_selected) {
          const badge = createElement("span", "image-candidate-badge", "定稿");
          badge.dataset.state = "final";
          thumb.append(badge);
        }
        const meta = createElement("span", "image-candidate-meta");
        meta.append(
          createElement(
            "span",
            "image-candidate-path",
            baseName(image.relative_path)
          )
        );
        pick.append(thumb, meta);
        const actions = createElement("div", "image-candidate-actions");
        const preview = createElement("button", "quiet", "放大预览");
        preview.type = "button";
        preview.setAttribute("data-image-preview-id", image.asset_id);
        preview.disabled = !source;
        const finalize = createElement(
          "button",
          "quiet image-candidate-final",
          image.is_selected ? "已定稿" : "设为定稿"
        );
        finalize.type = "button";
        finalize.setAttribute("data-image-final-id", image.asset_id);
        finalize.disabled =
          this.selectBusy || image.is_selected || !image.available;
        actions.append(preview, finalize);
        card.append(pick, actions);
        grid.append(card);
      }
    }

    async finalizeCandidate(assetId) {
      const id = asText(assetId);
      const image = this.images.find((item) => item.asset_id === id);
      if (!image || this.selectBusy || image.is_selected || !image.available) {
        return;
      }
      if (image.asset_id !== this.selectedImageId) {
        await this.flushPending();
        this.selectedImageId = image.asset_id;
        this.renderCandidates();
        this.renderDetails(true);
        if (this.mode === "shot") this.renderShotContext();
      }
      await this.selectFinal();
    }

    async selectCandidate(assetId, previewOnly) {
      if (!assetId) return;
      const image = this.images.find((item) => item.asset_id === assetId);
      if (!image) return;
      if (image.asset_id !== this.selectedImageId) {
        await this.flushPending();
        this.selectedImageId = assetId;
        this.renderCandidates();
        this.renderDetails(true);
        if (this.mode === "shot") this.renderShotContext();
      }
      if (previewOnly) this.openLightbox();
    }

    async openGalleryCard(assetId) {
      const id = asText(assetId);
      if (!id) return;
      const epoch = this.epoch;
      const project = this.projectKey;
      if (this.mode !== "public") this.activateTab("public");
      if (!this.assets.some((asset) => asset.id === id)) {
        await this.loadAssets();
      }
      if (
        epoch !== this.epoch ||
        project !== this.projectKey ||
        !this.assets.some((asset) => asset.id === id)
      ) {
        return;
      }
      this.view = "detail";
      if (this.els.panelPublic) {
        this.els.panelPublic.dataset.view = "detail";
      }
      if (this.els.publicStage) this.els.publicStage.hidden = false;
      await this.switchOwner(id);
    }

    async showGallery() {
      await this.flushPending();
      this.view = "gallery";
      if (this.mode === "public" && this.els.panelPublic) {
        this.els.panelPublic.dataset.view = "gallery";
      }
      if (this.els.publicStage) this.els.publicStage.hidden = true;
      this.renderAssets();
    }

    renderDetails(force) {
      const fields = this.els.detailsFields;
      const empty = this.els.detailsEmpty;
      const state = this.els.detailsState;
      if (!fields || !empty || !state) return;
      const image = this.currentImage();
      if (!image) {
        empty.hidden = false;
        fields.hidden = true;
        state.textContent = "未选择";
        return;
      }
      empty.hidden = true;
      fields.hidden = false;
      state.textContent = image.is_selected
        ? "最终"
        : image.available
          ? "候选"
          : "不可用";
      if (this.els.detailsPath) {
        const relativePath =
          asText(image.relative_path) || asText(image.asset_id);
        this.els.detailsPath.textContent = baseName(relativePath);
        this.els.detailsPath.title = relativePath;
      }
      const source = this.imageSource(image);
      if (this.els.detailsThumb) {
        if (source && this.els.detailsThumb.getAttribute("src") !== source) {
          this.els.detailsThumb.src = source;
        }
        if (!source) this.els.detailsThumb.removeAttribute("src");
        this.els.detailsThumb.alt = image.relative_path || "图片";
      }
      if (this.els.detailsPreview) {
        this.els.detailsPreview.disabled = !source;
      }
      if (this.els.detailsZoom) {
        this.els.detailsZoom.disabled = !source;
      }
      if (this.els.detailsSelect) {
        this.els.detailsSelect.disabled =
          this.selectBusy || image.is_selected || !image.available;
        this.els.detailsSelect.textContent = image.is_selected
          ? "已是定稿"
          : "设为定稿";
      }
      const draft = this.metadataDrafts.get(image.asset_id);
      const values = draft || {
        prompt: image.prompt,
        revision_note: image.revision_note,
        source_tool: image.source_tool,
      };
      const inputs = [
        [this.els.detailsPrompt, "prompt"],
        [this.els.detailsRevision, "revision_note"],
      ];
      for (const [input, key] of inputs) {
        if (!input) continue;
        if (document.activeElement === input) continue;
        const next = asText(values[key]);
        if (input.value !== next || force) input.value = next;
      }
      this.setSaveState(image.asset_id);
    }

    metadataInput(field, value) {
      const image = this.currentImage();
      if (!image) return;
      const draft = this.metadataDrafts.get(image.asset_id) || {
        prompt: image.prompt,
        revision_note: image.revision_note,
        source_tool: image.source_tool,
      };
      draft[field] = asText(value);
      this.metadataDrafts.set(image.asset_id, draft);
      this.metadataStates.set(image.asset_id, {
        text: "未保存",
        kind: "dirty",
      });
      this.setSaveState(image.asset_id);
      this.scheduleMetadataSave(image.asset_id);
    }

    scheduleMetadataSave(assetId) {
      const existing = this.metadataTimers.get(assetId);
      if (existing !== undefined) window.clearTimeout(existing);
      const timer = window.setTimeout(() => {
        this.metadataTimers.delete(assetId);
        this.background(() => this.queueMetadataSave(assetId));
      }, METADATA_SAVE_DELAY);
      this.metadataTimers.set(assetId, timer);
    }

    queueMetadataSave(assetId) {
      const draft = this.metadataDrafts.get(assetId);
      if (!draft) return this.metadataChain;
      const pending = this.metadataPending.get(assetId);
      if (
        pending &&
        pending.epoch === this.epoch &&
        pending.project === this.projectKey &&
        pending.seq === this.metadataSeq.get(assetId) &&
        sameFields(pending.fields, draft)
      ) {
        return this.metadataChain;
      }
      const seq = (this.metadataSeq.get(assetId) || 0) + 1;
      this.metadataSeq.set(assetId, seq);
      const snapshot = {
        project: this.projectKey,
        epoch: this.epoch,
        assetId,
        mode: this.mode,
        shotId: this.shotId,
        fields: {
          prompt: asText(draft.prompt),
          revision_note: asText(draft.revision_note),
          source_tool: asText(draft.source_tool),
        },
        seq,
      };
      this.metadataPending.set(assetId, snapshot);
      this.metadataStates.set(assetId, { text: "保存中…", kind: "saving" });
      this.setSaveState(assetId);
      const task = async () => {
        if (
          snapshot.project !== this.projectKey ||
          snapshot.epoch !== this.epoch
        ) {
          return;
        }
        try {
          const saved =
            snapshot.mode === "shot"
              ? await this.api("/api/shot/image", {
                  method: "POST",
                  body: Object.assign(
                    { shot_id: snapshot.shotId, asset_id: assetId },
                    snapshot.fields
                  ),
                })
              : await this.api("/api/public-assets/image", {
                  method: "POST",
                  body: Object.assign({ asset_id: assetId }, snapshot.fields),
                });
          if (
            snapshot.project !== this.projectKey ||
            snapshot.epoch !== this.epoch ||
            seq !== this.metadataSeq.get(assetId)
          ) {
            return;
          }
          const image = this.images.find(
            (item) => item.asset_id === assetId
          );
          if (image) {
            image.prompt = asText(
              saved && saved.prompt !== undefined
                ? saved.prompt
                : snapshot.fields.prompt
            );
            image.revision_note = asText(
              saved && saved.revision_note !== undefined
                ? saved.revision_note
                : snapshot.fields.revision_note
            );
            image.source_tool = asText(
              saved && saved.source_tool !== undefined
                ? saved.source_tool
                : snapshot.fields.source_tool
            );
          }
          const current = this.metadataDrafts.get(assetId);
          if (!current || sameFields(current, snapshot.fields)) {
            this.metadataDrafts.delete(assetId);
            this.metadataStates.set(assetId, {
              text: "已保存",
              kind: "saved",
            });
          } else {
            this.metadataStates.set(assetId, {
              text: "未保存",
              kind: "dirty",
            });
          }
          this.setSaveState(assetId);
        } catch (error) {
          if (
            snapshot.project !== this.projectKey ||
            snapshot.epoch !== this.epoch ||
            seq !== this.metadataSeq.get(assetId)
          ) {
            return;
          }
          this.metadataStates.set(assetId, {
            text: "保存失败",
            kind: "error",
          });
          this.setSaveState(assetId);
          this.notice(
            `图片元数据保存失败：${errorMessage(error)}`,
            "error"
          );
        } finally {
          const latest = this.metadataPending.get(assetId);
          if (latest && latest.seq === snapshot.seq) {
            this.metadataPending.delete(assetId);
          }
        }
      };
      this.metadataChain = this.metadataChain.then(task, task);
      return this.metadataChain;
    }

    async flushMetadataFor(assetId) {
      if (!assetId) return;
      const timer = this.metadataTimers.get(assetId);
      if (timer !== undefined) {
        window.clearTimeout(timer);
        this.metadataTimers.delete(assetId);
      }
      if (this.metadataDrafts.has(assetId)) {
        this.queueMetadataSave(assetId);
      }
      await this.metadataChain;
    }

    async flushPending() {
      for (const assetId of Array.from(this.metadataTimers.keys())) {
        const timer = this.metadataTimers.get(assetId);
        if (timer !== undefined) window.clearTimeout(timer);
        this.metadataTimers.delete(assetId);
      }
      const ownerFlush = this.flushOwner();
      for (const assetId of Array.from(this.metadataDrafts.keys())) {
        this.queueMetadataSave(assetId);
      }
      await ownerFlush;
      await this.metadataChain;
      await this.flushAllShotEditors();
    }

    flush() {
      return this.flushPending();
    }

    ownerDescriptionInput() {
      if (!this.owner) return;
      const value = this.els.ownerDescription
        ? this.els.ownerDescription.value
        : "";
      this.owner.description = value;
      if (asText(this.owner.legacy_description)) {
        this.owner.legacy_description = value;
      }
      this.ownerDirty = true;
      this.renderOwner();
      this.scheduleOwnerSave();
    }

    ownerTemplateInput(key, value) {
      if (!this.owner || !key) return;
      if (!this.owner.template || typeof this.owner.template !== "object") {
        this.owner.template = {};
      }
      this.owner.template[key] = asText(value);
      this.ownerDirty = true;
      this.renderOwner();
      this.scheduleOwnerSave();
    }

    scheduleOwnerSave() {
      if (this.ownerTimer !== null) window.clearTimeout(this.ownerTimer);
      this.ownerTimer = window.setTimeout(() => {
        this.ownerTimer = null;
        this.background(() => this.queueOwnerSave());
      }, OWNER_SAVE_DELAY);
    }

    queueOwnerSave() {
      if (!this.ownerId || !this.owner) return this.ownerChain;
      const project = this.projectKey;
      const epoch = this.epoch;
      const id = this.ownerId;
      const description = asText(this.owner.description);
      const template = normalizeTemplate(this.owner.template);
      const hasLegacy = this.ownerHasLegacy();
      const pending = this.ownerPending;
      if (
        pending &&
        pending.epoch === epoch &&
        pending.project === project &&
        pending.id === id &&
        pending.seq === this.ownerSaveSeq &&
        pending.description === description &&
        pending.hasLegacy === hasLegacy &&
        sameTemplate(pending.template, template)
      ) {
        return this.ownerChain;
      }
      const seq = this.ownerSaveSeq + 1;
      this.ownerSaveSeq = seq;
      const snapshot = {
        project,
        epoch,
        id,
        description,
        template,
        hasLegacy,
        seq,
      };
      this.ownerPending = snapshot;
      this.renderOwner();
      const task = async () => {
        if (
          snapshot.project !== this.projectKey ||
          snapshot.epoch !== this.epoch ||
          this.ownerId !== snapshot.id
        ) {
          return;
        }
        try {
          const body = {
            id: snapshot.id,
            template: snapshot.template,
          };
          if (snapshot.hasLegacy) body.description = snapshot.description;
          await this.api("/api/public-assets/patch", {
            method: "POST",
            body,
          });
          if (
            snapshot.project !== this.projectKey ||
            snapshot.epoch !== this.epoch ||
            this.ownerId !== snapshot.id ||
            seq !== this.ownerSaveSeq
          ) {
            return;
          }
          if (
            this.owner &&
            this.owner.id === snapshot.id &&
            asText(this.owner.description) === snapshot.description &&
            sameTemplate(this.owner.template, snapshot.template)
          ) {
            this.owner.template = normalizeTemplate(snapshot.template);
            if (asText(this.owner.legacy_description)) {
              this.owner.legacy_description = snapshot.description;
            }
            this.ownerDirty = false;
            this.updateAssetEntry();
          }
          this.invalidateSidebar(snapshot.id, snapshot.description);
          this.renderOwner();
        } catch (error) {
          if (
            snapshot.project !== this.projectKey ||
            snapshot.epoch !== this.epoch ||
            this.ownerId !== snapshot.id ||
            seq !== this.ownerSaveSeq
          ) {
            return;
          }
          this.notice(
            `素材字段保存失败：${errorMessage(error)}`,
            "error"
          );
          this.renderOwner();
        } finally {
          const latest = this.ownerPending;
          if (latest && latest.seq === snapshot.seq) {
            this.ownerPending = null;
          }
        }
      };
      this.ownerChain = this.ownerChain.then(task, task);
      return this.ownerChain;
    }

    async flushOwner() {
      if (this.ownerTimer !== null) {
        window.clearTimeout(this.ownerTimer);
        this.ownerTimer = null;
      }
      if (this.ownerDirty) this.queueOwnerSave();
      await this.ownerChain;
    }

    assetTemplateFields(category) {
      if (category === "scene") {
        return [
          ["environment", "环境与光线"],
          ["style", "风格元素"],
          ["notes", "备注"],
        ];
      }
      if (category === "prop") {
        return [
          ["material", "外观材质"],
          ["usage", "用途细节"],
          ["notes", "备注"],
        ];
      }
      return [
        ["appearance", "外貌形象"],
        ["personality", "性格气质"],
        ["notes", "备注"],
      ];
    }

    renderAssetFormFields() {
      const category = this.els.assetCategory
        ? this.els.assetCategory.value
        : "character";
      const categoryName = categoryLabel(category);
      const nameLabel =
        { character: "姓名", scene: "场景名", prop: "道具名" }[category] ||
        "姓名";
      if (this.els.assetName) {
        this.els.assetName.placeholder = nameLabel;
        this.els.assetName.setAttribute("aria-label", nameLabel);
      }
      const container = document.getElementById("image-asset-fields");
      if (!container) return;
      clearNode(container);
      for (const [key, label] of this.assetTemplateFields(category)) {
        const field = createElement("label", "image-asset-field");
        field.append(createElement("span", "", label));
        const input = createElement("input");
        input.type = "text";
        input.maxLength = 10000;
        input.autocomplete = "off";
        input.setAttribute("data-image-template-field", key);
        input.setAttribute("aria-label", `${categoryName}${label}`);
        field.append(input);
        container.append(field);
      }
    }

    toggleAssetForm() {
      if (!this.els.assetForm) return;
      if (!this.els.assetForm.hidden) {
        this.closeAssetForm();
        return;
      }
      this.openAssetForm();
    }

    openAssetForm() {
      if (!this.els.assetForm) return;
      this.els.assetForm.hidden = false;
      if (this.els.assetCategory) {
        this.els.assetCategory.value =
          this.category === "all" ? "character" : this.category;
      }
      this.renderAssetFormFields();
      if (this.els.assetName) {
        this.els.assetName.value = "";
        this.els.assetName.focus();
      }
    }

    closeAssetForm() {
      if (!this.els.assetForm) return;
      this.els.assetForm.hidden = true;
      if (this.els.assetName) this.els.assetName.value = "";
      const fields = document.getElementById("image-asset-fields");
      if (fields) clearNode(fields);
    }

    async createAsset() {
      if (this.createBusy) return;
      const name = this.els.assetName
        ? this.els.assetName.value.trim()
        : "";
      if (!name) {
        this.notice("请输入素材名称。", "copper");
        if (this.els.assetName) this.els.assetName.focus();
        return;
      }
      const category = this.els.assetCategory
        ? this.els.assetCategory.value
        : "character";
      const template = {};
      const fields = document.getElementById("image-asset-fields");
      if (fields) {
        for (const input of fields.querySelectorAll(
          "[data-image-template-field]"
        )) {
          template[input.getAttribute("data-image-template-field")] =
            input.value.trim();
        }
      }
      const epoch = this.epoch;
      const project = this.currentProject();
      this.createBusy = true;
      this.syncControls();
      try {
        await this.flushPending();
        const created = await this.api("/api/public-assets/create", {
          method: "POST",
          body: { category, name, template },
        });
        if (epoch !== this.epoch || project !== this.contextKey()) return;
        this.closeAssetForm();
        this.invalidateSidebar();
        if (created && created.category) {
          this.category = created.category;
          this.syncCategoryButtons();
        }
        const createdId = created && created.id ? asText(created.id) : "";
        await this.loadAssets({ selectId: createdId });
        this.notice(`已新建素材：${name}`, "ok");
      } finally {
        this.createBusy = false;
        this.syncControls();
      }
    }

    async extractAssets() {
      if (this.extractBusy) return;
      const epoch = this.epoch;
      const project = this.currentProject();
      this.extractBusy = true;
      this.syncControls();
      this.setPublicStatus("提取中…", "loading");
      try {
        const result = await this.api("/api/public-assets/extract", {
          method: "POST",
          body: {},
        });
        if (epoch !== this.epoch || project !== this.contextKey()) return;
        await this.loadAssets();
        this.invalidateSidebar();
        const count =
          result && Number.isFinite(Number(result.created_count))
            ? Number(result.created_count)
            : 0;
        this.notice(`已从分镜提取 ${count} 个素材。`, "ok");
      } finally {
        this.extractBusy = false;
        this.syncControls();
      }
    }

    imageFiles(fileList) {
      return Array.from(fileList || []).filter((file) => {
        if (!file) return false;
        const type = asText(file.type);
        const name = asText(file.name);
        return type.indexOf("image/") === 0 || IMAGE_SUFFIX_RE.test(name);
      });
    }

    async rawUpload(ownerId, file, sourceTool) {
      await this.ensureSession();
      const token = this.token();
      if (!token) throw new Error("会话令牌不可用");
      const shotMode = this.mode === "shot";
      const query = shotMode
        ? new URLSearchParams({
            shot_id: this.shotId,
            episode: this.episode,
            filename: asText(file.name),
            kind: "image",
            source_tool: asText(sourceTool),
          })
        : new URLSearchParams({
            id: ownerId,
            filename: asText(file.name),
            source_tool: asText(sourceTool),
          });
      const endpoint = shotMode
        ? "/api/archive/upload"
        : "/api/public-assets/upload";
      const response = await fetch(`${endpoint}?${query.toString()}`, {
          method: "POST",
          headers: {
            Accept: "application/json",
            "X-Canvas-Token": token,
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
        const failure = new Error(
          data && data.error
            ? data.error
            : `上传失败（HTTP ${response.status}）`
        );
        failure.status = response.status;
        failure.data = data;
        throw failure;
      }
      return data;
    }

    async uploadFiles(fileList) {
      const shotMode = this.mode === "shot";
      if (shotMode ? !this.shotId : !this.ownerId) {
        this.notice(
          shotMode ? "请先选择镜头。" : "请先选择公共资产。",
          "copper"
        );
        return;
      }
      const files = this.imageFiles(fileList);
      if (files.length === 0) {
        this.notice("没有可上传的图片。", "copper");
        return;
      }
      if (this.uploadBusy) return;
      this.uploadBusy = true;
      this.syncControls();
      const epoch = this.epoch;
      const project = this.projectKey;
      const ownerId = this.ownerId;
      const shotId = this.shotId;
      const ownerSeq = this.ownerSeq;
      const sourceTool = SOURCE_TOOL_DEFAULT;
      let uploaded = 0;
      let lastId = "";
      try {
        for (let index = 0; index < files.length; index += 1) {
          if (
            epoch !== this.epoch ||
            project !== this.projectKey ||
            (shotMode ? shotId !== this.shotId : ownerId !== this.ownerId) ||
            ownerSeq !== this.ownerSeq
          ) {
            break;
          }
          this.setUploadStatus(
            `正在上传 ${index + 1}/${files.length}：${files[index].name}`,
            "loading"
          );
          const result = await this.rawUpload(ownerId, files[index], sourceTool);
          uploaded += 1;
          if (result && (result.asset_id || result.id)) {
            lastId = asText(result.asset_id || result.id);
          }
        }
        if (
          epoch === this.epoch &&
          project === this.projectKey &&
          (shotMode ? shotId === this.shotId : ownerId === this.ownerId) &&
          ownerSeq === this.ownerSeq
        ) {
          if (lastId) this.selectedImageId = lastId;
          if (shotMode) {
            await this.loadShotImages();
            await this.refreshShotContext();
          } else {
            await this.loadOwnerImages();
          }
          this.setUploadStatus(
            uploaded > 0 ? `已上传 ${uploaded} 张图片。` : "未上传图片。",
            uploaded > 0 ? "ready" : ""
          );
          if (uploaded > 0) {
            this.invalidateSidebar();
          }
        }
      } catch (error) {
        this.setUploadStatus("上传失败", "error");
        this.notice(`图片上传失败：${errorMessage(error)}`, "error");
      } finally {
        this.uploadBusy = false;
        if (this.els.uploadFiles) this.els.uploadFiles.value = "";
        this.syncControls();
      }
    }

    async loadInbox() {
      if (!this.els.inbox && !this.els.inboxList) return;
      const epoch = this.epoch;
      const project = this.currentProject();
      const seq = (this.inboxSeq += 1);
      this.inboxBusy = true;
      this.syncControls();
      try {
        const data = await this.api("/api/inbox");
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          seq !== this.inboxSeq
        ) {
          return;
        }
        const items = Array.isArray(data) ? data : [];
        this.inbox = items
          .map(normalizeInbox)
          .filter(
            (item) =>
              item.asset_type === "image" && item.relative_path
          );
      } catch (error) {
        if (
          epoch !== this.epoch ||
          project !== this.contextKey() ||
          seq !== this.inboxSeq
        ) {
          return;
        }
        this.notice(`待归类载入失败：${errorMessage(error)}`, "error");
      } finally {
        if (seq === this.inboxSeq) {
          this.inboxBusy = false;
          this.renderInbox();
          this.syncControls();
        }
      }
    }

    renderInbox() {
      const list = this.els.inboxList;
      if (!list) return;
      clearNode(list);
      if (this.els.inbox) {
        this.els.inbox.hidden = this.inbox.length === 0;
      }
      if (this.els.inboxCount) {
        this.els.inboxCount.textContent = String(this.inbox.length);
      }
      if (this.els.inboxEmpty) {
        this.els.inboxEmpty.hidden = this.inbox.length > 0;
      }
      for (const item of this.inbox) {
        const row = createElement("li", "image-inbox-item");
        const head = createElement("div", "image-inbox-head");
        head.append(
          createElement(
            "span",
            "image-inbox-name",
            item.name || baseName(item.relative_path)
          ),
          createElement("span", "count", "图片")
        );
        const meta = createElement("div", "image-inbox-meta");
        meta.append(
          createElement(
            "span",
            "",
            `${formatSize(item.size)} · ${item.asset_id ? "已登记" : "未登记"}`
          ),
          createElement("span", "", item.relative_path)
        );
        const actions = createElement("div", "image-inbox-actions");
        const move = createElement(
          "button",
          "quiet",
          this.mode === "shot" ? "移入当前镜头" : "移入当前资产"
        );
        move.type = "button";
        move.setAttribute("data-image-inbox-path", item.relative_path);
        move.disabled =
          this.inboxBusy ||
          !(this.mode === "shot" ? this.shotId : this.ownerId) ||
          Boolean(item.asset_id);
        actions.append(move);
        row.append(head, meta, actions);
        list.append(row);
      }
    }

    async moveInbox(relativePath) {
      const shotMode = this.mode === "shot";
      if (shotMode ? !this.shotId : !this.ownerId) {
        this.notice(
          shotMode ? "请先选择镜头。" : "请先选择公共资产。",
          "copper"
        );
        return;
      }
      if (!relativePath || this.inboxBusy) return;
      const epoch = this.epoch;
      const project = this.projectKey;
      const ownerId = this.ownerId;
      const shotId = this.shotId;
      const ownerSeq = this.ownerSeq;
      this.inboxBusy = true;
      this.syncControls();
      try {
        const result = await this.api(
          shotMode ? "/api/archive/inbox" : "/api/public-assets/inbox",
          {
            method: "POST",
            body: shotMode
              ? {
                  shot_id: shotId,
                  episode: this.episode,
                  relative_path: relativePath,
                  kind: "image",
                  source_tool: SOURCE_TOOL_DEFAULT,
                }
              : {
                  id: ownerId,
                  relative_path: relativePath,
                  source_tool: SOURCE_TOOL_DEFAULT,
                },
          }
        );
        if (
          epoch !== this.epoch ||
          project !== this.projectKey ||
          (shotMode ? shotId !== this.shotId : ownerId !== this.ownerId) ||
          ownerSeq !== this.ownerSeq
        ) {
          return;
        }
        if (result && (result.asset_id || result.id)) {
          this.selectedImageId = asText(result.asset_id || result.id);
        }
        if (shotMode) {
          await this.loadShotImages();
          await this.refreshShotContext();
        } else {
          await this.loadOwnerImages();
        }
        await this.loadInbox();
        if (result && result.warning) {
          this.notice(result.warning, "copper");
        } else {
          this.notice(
            shotMode
              ? `已归档到当前镜头：${baseName(relativePath)}`
              : `已移入当前素材：${baseName(relativePath)}`,
            "ok"
          );
        }
      } catch (error) {
        this.notice(`移入失败：${errorMessage(error)}`, "error");
      } finally {
        this.inboxBusy = false;
        this.syncControls();
      }
    }

    async selectFinal() {
      const image = this.currentImage();
      const shotMode = this.mode === "shot";
      const targetId = shotMode ? this.shotId : this.ownerId;
      if (!targetId || !image || this.selectBusy) return;
      if (image.is_selected || !image.available) return;
      const epoch = this.epoch;
      const project = this.projectKey;
      const ownerId = this.ownerId;
      const shotId = this.shotId;
      this.selectBusy = true;
      this.syncControls();
      this.renderDetails(false);
      try {
        await this.flushPending();
        const result = shotMode
          ? await this.api("/api/shot/image/select", {
              method: "POST",
              body: {
                shot_id: shotId,
                asset_id: image.asset_id,
                episode: this.episode,
              },
            })
          : await this.api("/api/public-assets/select", {
              method: "POST",
              body: { id: ownerId, asset_id: image.asset_id },
            });
        if (
          epoch !== this.epoch ||
          project !== this.projectKey ||
          (shotMode ? shotId !== this.shotId : ownerId !== this.ownerId)
        ) {
          return;
        }
        for (const item of this.images) {
          item.is_selected = item.asset_id === image.asset_id;
        }
        if (shotMode) {
          if (this.activeShot) {
            this.activeShot.thumbnail_url =
              result && typeof result.thumbnail_url === "string"
                ? safeMediaUrl(result.thumbnail_url)
                : image.thumbnail_url;
          }
          await this.refreshShotContext();
          this.renderCandidates();
          this.renderDetails(false);
          this.renderShotContext();
          this.notice("已将图片设为该镜头定稿。", "ok");
          return;
        }
        if (this.owner) this.owner.selected_asset_id = image.asset_id;
        const entry = this.assets.find((asset) => asset.id === ownerId);
        if (entry) {
          entry.selected_asset_id = image.asset_id;
          if (result && typeof result.thumbnail_url === "string") {
            entry.thumbnail_url = safeMediaUrl(result.thumbnail_url);
          }
        }
        this.renderAssets();
        this.renderCandidates();
        this.renderDetails(false);
        this.invalidateSidebar();
        this.notice("已将图片设为定稿。", "ok");
      } catch (error) {
        this.notice(`设为定稿失败：${errorMessage(error)}`, "error");
      } finally {
        this.selectBusy = false;
        this.syncControls();
        this.renderDetails(false);
      }
    }

    openLightbox(target) {
      const image = target || this.currentImage();
      const lightbox = this.els.lightbox;
      if (!image || !lightbox) return;
      const source = this.imageSource(image);
      if (!source) {
        this.notice("图片不可用，无法预览。", "copper");
        return;
      }
      if (this.els.lightboxPath) {
        this.els.lightboxPath.textContent =
          image.relative_path || image.asset_id;
      }
      if (this.els.lightboxImage) {
        this.els.lightboxImage.src = source;
        this.els.lightboxImage.alt = image.relative_path || "图片";
      }
      if (!lightbox.open) lightbox.showModal();
      if (this.els.lightboxClose) this.els.lightboxClose.focus();
    }

    closeLightbox() {
      const lightbox = this.els.lightbox;
      if (lightbox && lightbox.open) lightbox.close();
      this.resetLightbox();
    }

    resetLightbox() {
      if (this.els.lightboxImage) {
        this.els.lightboxImage.removeAttribute("src");
        this.els.lightboxImage.alt = "";
      }
      if (this.els.lightboxPath) this.els.lightboxPath.textContent = "";
    }

    async copyPrompt() {
      const prompt = this.els.detailsPrompt
        ? this.els.detailsPrompt.value
        : "";
      if (!prompt.trim()) {
        this.notice("提示词为空，未复制。", "copper");
        return;
      }
      const copied = await this.copyText(prompt, this.els.copyPrompt);
      this.notice(
        copied ? "提示词已复制。" : "无法自动复制，请手动选择提示词。",
        copied ? "ok" : "copper"
      );
    }

    async copyText(text, trigger) {
      if (typeof this.options.copyText === "function") {
        return this.options.copyText(text, trigger);
      }
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
          return true;
        }
      } catch (error) {
        return false;
      }
      return false;
    }

    taskContext() {
      const shotMode = this.mode === "shot";
      return {
        epoch: this.epoch,
        contextKey: this.contextKey(),
        mode: shotMode ? "shot" : "public",
        episode: shotMode ? this.episode : "",
        shotId: shotMode ? this.shotId : "",
        ownerId: !shotMode && this.view === "detail" ? this.ownerId : "",
      };
    }

    sameTaskContext(context) {
      if (!context) return false;
      const current = this.taskContext();
      return (
        context.epoch === current.epoch &&
        context.contextKey === current.contextKey &&
        context.mode === current.mode &&
        context.episode === current.episode &&
        context.shotId === current.shotId &&
        context.ownerId === current.ownerId
      );
    }

    taskContextQuery(context) {
      const query = new URLSearchParams();
      query.set("mode", context.mode);
      if (context.contextKey) query.set("context_key", context.contextKey);
      if (context.episode) query.set("episode", context.episode);
      if (context.shotId) query.set("shot_id", context.shotId);
      if (context.ownerId) query.set("asset_id", context.ownerId);
      return query;
    }

    async loadTasks() {
      const context = this.taskContext();
      const previous = this.tasksContext;
      if (
        !previous ||
        previous.epoch !== context.epoch ||
        previous.contextKey !== context.contextKey ||
        previous.mode !== context.mode ||
        previous.episode !== context.episode ||
        previous.shotId !== context.shotId ||
        previous.ownerId !== context.ownerId
      ) {
        this.taskStripOpen = false;
      }
      this.tasksContext = context;
      if (
        !context.contextKey ||
        (context.mode === "shot" ? !context.shotId : !context.ownerId)
      ) {
        this.tasks = [];
        this.renderTasks();
        return;
      }
      const seq = (this.tasksSeq += 1);
      this.taskBusy = true;
      this.syncControls();
      try {
        const query = new URLSearchParams();
        query.set(
          "target_type",
          context.mode === "shot" ? "shot_ref" : "public_asset"
        );
        query.set(
          "target_id",
          context.mode === "shot" ? context.shotId : context.ownerId
        );
        query.set("status", "pending");
        if (context.episode) query.set("episode", context.episode);
        const data = await this.api(
          `/api/generation-tasks?${query.toString()}`
        );
        if (!this.sameTaskContext(context) || seq !== this.tasksSeq) return;
        const payload = data && typeof data === "object" ? data : {};
        const items = Array.isArray(payload.tasks)
          ? payload.tasks
          : Array.isArray(payload.items)
            ? payload.items
            : Array.isArray(data)
              ? data
              : [];
        this.tasks = items.filter(
          (task) => task && typeof task === "object"
        );
        this.renderTasks();
      } catch (error) {
        if (this.sameTaskContext(context) && seq === this.tasksSeq) {
          this.notice(`生成任务载入失败：${errorMessage(error)}`, "error");
        }
      } finally {
        if (seq === this.tasksSeq) {
          this.taskBusy = false;
          this.syncControls();
        }
      }
    }

    taskId(task) {
      return task ? asText(task.id || task.task_id) : "";
    }

    taskPrompt(task) {
      if (!task) return "";
      const payload =
        task.payload && typeof task.payload === "object" ? task.payload : {};
      return asText(
        task.handoff_text ||
          task.handoff ||
          payload.handoff_text ||
          payload.handoff
      );
    }

    taskIsActive(task) {
      const status = asText(task && (task.status || task.state)).toLowerCase();
      return ![
        "done",
        "completed",
        "complete",
        "canceled",
        "cancelled",
        "failed",
        "error",
      ].includes(status);
    }

    taskStateLabel(status) {
      const value = asText(status).toLowerCase();
      if (["done", "completed", "complete"].includes(value)) return "已完成";
      if (["canceled", "cancelled"].includes(value)) return "已取消";
      if (["failed", "error"].includes(value)) return "失败";
      return "待出图";
    }

    renderTasks() {
      const tasks = this.tasks.filter(
        (task) => this.taskId(task) && this.taskIsActive(task)
      );
      const hasTasks = tasks.length > 0;
      if (!hasTasks) this.taskStripOpen = false;
      const open = hasTasks && this.taskStripOpen;
      if (this.els.taskBlock) this.els.taskBlock.hidden = !open;
      if (this.els.taskPending) {
        this.els.taskPending.hidden = !hasTasks || open;
        this.els.taskPending.setAttribute("aria-expanded", String(open));
      }
      if (this.els.taskPendingCount) {
        this.els.taskPendingCount.textContent = String(tasks.length);
      }
      if (this.els.taskCount) {
        this.els.taskCount.textContent = String(tasks.length);
      }
      if (this.els.taskEmpty) {
        this.els.taskEmpty.hidden = !open || hasTasks;
        this.els.taskEmpty.textContent = open ? "暂无生成任务。" : "";
      }
      const list = this.els.taskList;
      if (list) {
        clearNode(list);
        if (open) {
          tasks.forEach((task, index) => {
            const id = this.taskId(task);
            const status = asText(task.status || task.state || "pending");
            const active = this.taskIsActive(task);
            const card = createElement("article", "image-task-card");
            card.setAttribute("data-image-task-id", id);
            card.setAttribute("data-image-task-state", status);
            card.dataset.state = status;
            const head = createElement("div", "image-task-head");
            head.append(
              createElement("span", "image-task-title", `任务 #${index + 1}`),
              createElement(
                "span",
                "image-task-state",
                active ? "待出图" : this.taskStateLabel(status)
              )
            );
            card.append(head);
            const actions = createElement("div", "image-task-actions");
            const copy = createElement("button", "image-task-action", "复制指令");
            copy.type = "button";
            copy.setAttribute("data-image-task-copy", id);
            const complete = createElement(
              "button",
              "image-task-action",
              "回填图片"
            );
            complete.type = "button";
            complete.setAttribute("data-image-task-complete", id);
            if (!active) complete.dataset.imageTaskTerminal = "1";
            const cancel = createElement("button", "image-task-action", "取消");
            cancel.type = "button";
            cancel.setAttribute("data-image-task-cancel", id);
            if (!active) cancel.dataset.imageTaskTerminal = "1";
            const file = document.createElement("input");
            file.type = "file";
            file.accept = "image/*";
            file.hidden = true;
            file.setAttribute("data-image-task-file", id);
            actions.append(copy, complete, cancel, file);
            card.append(actions);
            list.append(card);
          });
        }
      }
      this.syncControls();
    }

    async createGenerationTask(nextVersion) {
      if (this.generationBusy || this.taskActionBusy.size > 0) return;
      const promptInput = nextVersion
        ? this.els.detailsPrompt
        : this.els.generationPrompt;
      const prompt = promptInput ? promptInput.value : "";
      const revision =
        nextVersion && this.els.detailsRevision
          ? this.els.detailsRevision.value
          : "";
      if (!prompt.trim()) {
        this.notice("提示词为空，未创建生成任务。", "copper");
        return;
      }
      const context = this.taskContext();
      if (context.mode === "shot" ? !context.shotId : !context.ownerId) {
        this.notice("请先选择镜头或素材。", "copper");
        return;
      }
      const epoch = this.epoch;
      this.generationBusy = true;
      this.syncControls();
      this.setStageStatus(
        nextVersion ? "创建下一版本任务…" : "创建生成任务…",
        "loading"
      );
      try {
        if (context.mode !== "shot") await this.flushOwner();
        if (epoch !== this.epoch || !this.sameTaskContext(context)) return;
        const response = await this.api("/api/generation-tasks", {
          method: "POST",
          body: {
            target_type:
              context.mode === "shot" ? "shot_ref" : "public_asset",
            target_id:
              context.mode === "shot" ? context.shotId : context.ownerId,
            prompt,
            revision_note: revision,
            episode: context.episode,
          },
        });
        if (epoch !== this.epoch || !this.sameTaskContext(context)) return;
        const handoff = asText(
          response && typeof response === "object"
            ? response.handoff_text || response.handoff
            : ""
        );
        const copied = handoff
          ? await this.copyText(
              handoff,
              nextVersion
                ? this.els.detailsNextVersion
                : this.els.detailsGenerate
            )
          : false;
        if (epoch !== this.epoch || !this.sameTaskContext(context)) return;
        this.notice(
          handoff
            ? copied
              ? "已创建生成任务，提示词已复制。"
              : "已创建生成任务，请手动复制提示词。"
            : "已创建生成任务，但未返回提示词。",
          handoff && copied ? "ok" : "copper"
        );
        this.setStageStatus("", "");
        await this.loadTasks();
        this.taskStripOpen = true;
        this.renderTasks();
      } catch (error) {
        if (epoch === this.epoch && this.sameTaskContext(context)) {
          this.notice(`创建生成任务失败：${errorMessage(error)}`, "error");
          this.setStageStatus("生成任务创建失败", "error");
        }
      } finally {
        this.generationBusy = false;
        this.syncControls();
      }
    }

    async copyTask(taskId, trigger) {
      const id = asText(taskId);
      if (!id) return;
      const task = this.tasks.find((item) => this.taskId(item) === id);
      if (!task) return;
      const text = this.taskPrompt(task);
      if (!text) {
        this.notice("任务提示词为空，未复制。", "copper");
        return;
      }
      const copied = await this.copyText(text, trigger);
      this.notice(
        copied ? "任务提示词已复制。" : "无法自动复制，请手动选择提示词。",
        copied ? "ok" : "copper"
      );
    }

    async completeTaskFile(taskId, file) {
      const id = asText(taskId);
      if (!id || !file || this.taskActionBusy.has(id)) return;
      const context = this.taskContext();
      const epoch = this.epoch;
      this.taskActionBusy.add(id);
      this.syncControls();
      try {
        await this.ensureSession();
        const form = new FormData();
        form.append("file", file);
        if (context.episode) form.append("episode", context.episode);
        const response = await fetch(
          `/api/generation-tasks/${encodeURIComponent(id)}/complete`,
          {
            method: "POST",
            headers: { "X-Canvas-Token": this.token() },
            body: form,
          }
        );
        if (!response.ok) {
          throw new Error(`上传失败（${response.status}）`);
        }
        if (epoch !== this.epoch || !this.sameTaskContext(context)) return;
        this.notice("任务结果已上传。", "ok");
        if (context.mode === "shot") await this.loadShotImages();
        else await this.loadOwnerImages();
        await this.loadTasks();
      } catch (error) {
        if (epoch === this.epoch && this.sameTaskContext(context)) {
          this.notice(`任务结果上传失败：${errorMessage(error)}`, "error");
        }
      } finally {
        this.taskActionBusy.delete(id);
        this.syncControls();
      }
    }

    async cancelGenerationTask(taskId) {
      const id = asText(taskId);
      if (!id || this.taskActionBusy.has(id)) return;
      const context = this.taskContext();
      const epoch = this.epoch;
      this.taskActionBusy.add(id);
      this.syncControls();
      try {
        await this.api(`/api/generation-tasks/${encodeURIComponent(id)}/cancel`, {
          method: "POST",
          body: { episode: context.episode },
        });
        if (epoch !== this.epoch || !this.sameTaskContext(context)) return;
        this.notice("生成任务已取消。", "ok");
        await this.loadTasks();
      } catch (error) {
        if (epoch === this.epoch && this.sameTaskContext(context)) {
          this.notice(`取消生成任务失败：${errorMessage(error)}`, "error");
        }
      } finally {
        this.taskActionBusy.delete(id);
        this.syncControls();
      }
    }

    syncControls() {
      if (!this.mounted) return;
      const els = this.els;
      const hasOwner =
        this.mode === "shot" ? Boolean(this.shotId) : Boolean(this.ownerId);
      const taskBusy =
        this.generationBusy || this.taskBusy || this.taskActionBusy.size > 0;
      if (els.detailsGenerate) {
        els.detailsGenerate.disabled = !hasOwner || taskBusy;
      }
      if (els.detailsNextVersion) {
        els.detailsNextVersion.disabled = !hasOwner || taskBusy;
      }
      if (els.taskList && typeof els.taskList.querySelectorAll === "function") {
        for (const button of els.taskList.querySelectorAll(
          "[data-image-task-copy], [data-image-task-complete], [data-image-task-cancel]"
        )) {
          button.disabled =
            taskBusy || button.dataset.imageTaskTerminal === "1";
        }
      }
      if (els.assetExtract) els.assetExtract.disabled = this.extractBusy;
      if (els.assetNew) els.assetNew.disabled = this.createBusy;
      if (els.assetCategory) els.assetCategory.disabled = this.createBusy;
      if (els.assetName) els.assetName.disabled = this.createBusy;
      const uploadDisabled = !hasOwner || this.uploadBusy;
      if (els.uploadFiles) els.uploadFiles.disabled = uploadDisabled;
      if (els.uploadPick) {
        els.uploadPick.setAttribute(
          "aria-disabled",
          String(uploadDisabled)
        );
      }
      if (els.inboxRefresh) els.inboxRefresh.disabled = this.inboxBusy;
    }
  }

  window.DramaCanvasImageWorkspace = {
    create(options) {
      return new ImageWorkspace(options);
    },
    buildInstructionText,
  };
})();
