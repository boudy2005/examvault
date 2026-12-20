(() => {
  "use strict";

  const MAX_PDF_BYTES = 20 * 1024 * 1024;
  const PASSCODE_STORAGE_KEY = "examvault_reviewer_passcode";

  const state = {
    activeView: "archive",
    archiveItems: [],
    archiveLoading: false,
    reviewer: {
      passcodeRequired: false,
      unlocked: false,
      statusFilter: "",
      items: [],
      selectedId: null,
      selectedSubmission: null,
      versions: [],
      previewBlobUrl: null,
      previewRequestCounter: 0
    }
  };

  // DOM References
  const els = {
    brandLink: document.getElementById("brand-link"),
    tabArchive: document.getElementById("tab-archive"),
    tabReviewer: document.getElementById("tab-reviewer"),
    viewArchive: document.getElementById("view-archive"),
    viewReviewer: document.getElementById("view-reviewer"),
    openSubmitModal: document.getElementById("open-submit-modal"),

    // Archive
    archiveFilterForm: document.getElementById("archive-filter-form"),
    archiveQ: document.getElementById("archive-q"),
    archiveCourse: document.getElementById("archive-course"),
    archiveSemester: document.getElementById("archive-semester"),
    archiveType: document.getElementById("archive-type"),
    archiveResetBtn: document.getElementById("archive-reset-btn"),
    archiveResultCount: document.getElementById("archive-result-count"),
    archiveStatusBanner: document.getElementById("archive-status-banner"),
    archiveTableWrap: document.getElementById("archive-table-wrap"),
    archiveTbody: document.getElementById("archive-tbody"),
    archiveEmptyState: document.getElementById("archive-empty-state"),

    // Inspect Drawer
    inspectDrawerBackdrop: document.getElementById("inspect-drawer-backdrop"),
    closeInspectDrawer: document.getElementById("close-inspect-drawer"),
    drawerTitle: document.getElementById("drawer-title"),
    drawerMeta: document.getElementById("drawer-meta"),
    drawerStatus: document.getElementById("drawer-status"),
    drawerCourseSemester: document.getElementById("drawer-course-semester"),
    drawerExamType: document.getElementById("drawer-exam-type"),
    drawerVersion: document.getElementById("drawer-version"),
    drawerPublished: document.getElementById("drawer-published"),
    drawerReviewerNote: document.getElementById("drawer-reviewer-note"),
    drawerDownloadLatest: document.getElementById("drawer-download-latest"),
    drawerVersionsStatus: document.getElementById("drawer-versions-status"),
    drawerVersionsList: document.getElementById("drawer-versions-list"),

    // Submit Modal
    submitModalBackdrop: document.getElementById("submit-modal-backdrop"),
    closeSubmitModal: document.getElementById("close-submit-modal"),
    cancelSubmitModal: document.getElementById("cancel-submit-modal"),
    submitExamForm: document.getElementById("submit-exam-form"),
    subCourseCode: document.getElementById("sub-course-code"),
    subSemester: document.getElementById("sub-semester"),
    subExamType: document.getElementById("sub-exam-type"),
    subDisplayTitle: document.getElementById("sub-display-title"),
    subFile: document.getElementById("sub-file"),
    submitFeedback: document.getElementById("submit-feedback"),
    submitExamBtn: document.getElementById("submit-exam-btn"),

    // Reviewer Queue Auth & Filters
    reviewerSessionActions: document.getElementById("reviewer-session-actions"),
    lockSessionBtn: document.getElementById("lock-session-btn"),
    reviewerUnlockPanel: document.getElementById("reviewer-unlock-panel"),
    reviewerUnlockForm: document.getElementById("reviewer-unlock-form"),
    reviewerPasscodeInput: document.getElementById("reviewer-passcode-input"),
    unlockSubmitBtn: document.getElementById("unlock-submit-btn"),
    unlockError: document.getElementById("unlock-error"),
    reviewerAuthError: document.getElementById("reviewer-auth-error"),
    reviewerWorkspace: document.getElementById("reviewer-workspace"),
    reviewerStatusTabs: document.getElementById("reviewer-status-tabs"),
    reviewerFilterForm: document.getElementById("reviewer-filter-form"),
    revFilterCourse: document.getElementById("rev-filter-course"),
    revFilterSemester: document.getElementById("rev-filter-semester"),
    revFilterType: document.getElementById("rev-filter-type"),
    revResetBtn: document.getElementById("rev-reset-btn"),
    reviewerResultCount: document.getElementById("reviewer-result-count"),
    reviewerStatusBanner: document.getElementById("reviewer-status-banner"),
    reviewerTableWrap: document.getElementById("reviewer-table-wrap"),
    reviewerTbody: document.getElementById("reviewer-tbody"),
    reviewerEmptyState: document.getElementById("reviewer-empty-state"),

    // Review Workbench
    reviewWorkbench: document.getElementById("review-workbench"),
    workbenchHeading: document.getElementById("workbench-heading"),
    workbenchSubtitle: document.getElementById("workbench-subtitle"),
    closeWorkbenchBtn: document.getElementById("close-workbench-btn"),
    previewVersionSelect: document.getElementById("preview-version-select"),
    previewOpenTab: document.getElementById("preview-open-tab"),
    previewErrorBanner: document.getElementById("preview-error-banner"),
    previewLoading: document.getElementById("preview-loading"),
    pdfPreviewFrame: document.getElementById("pdf-preview-frame"),
    wbStatusCell: document.getElementById("wb-status-cell"),
    wbObjectKey: document.getElementById("wb-object-key"),
    wbCurrentVersion: document.getElementById("wb-current-version"),
    wbSemester: document.getElementById("wb-semester"),
    moderationForm: document.getElementById("moderation-form"),
    wbCourseCode: document.getElementById("wb-course-code"),
    wbExamType: document.getElementById("wb-exam-type"),
    wbDisplayTitle: document.getElementById("wb-display-title"),
    wbReviewerNote: document.getElementById("wb-reviewer-note"),
    wbActionFeedback: document.getElementById("wb-action-feedback"),
    btnApprove: document.getElementById("btn-approve"),
    btnKeepPending: document.getElementById("btn-keep-pending"),
    btnReject: document.getElementById("btn-reject"),
    revisionUploadForm: document.getElementById("revision-upload-form"),
    revisionFileInput: document.getElementById("revision-file-input"),
    revisionFeedback: document.getElementById("revision-feedback"),
    btnUploadRevision: document.getElementById("btn-upload-revision"),

    // AI Agent Review Requests (Reviewer Queue)
    reviewRequestsCount: document.getElementById("review-requests-count"),
    reviewRequestsBanner: document.getElementById("review-requests-banner"),
    reviewRequestsTableWrap: document.getElementById("review-requests-table-wrap"),
    reviewRequestsTbody: document.getElementById("review-requests-tbody"),
    reviewRequestsEmpty: document.getElementById("review-requests-empty"),

    // Optional In-App AI Agent (Student Archive)
    agentChatPanel: document.getElementById("agent-chat-panel"),
    agentModelLabel: document.getElementById("agent-model-label"),
    agentChatForm: document.getElementById("agent-chat-form"),
    agentChatInput: document.getElementById("agent-chat-input"),
    agentChatSubmit: document.getElementById("agent-chat-submit"),
    agentChatBanner: document.getElementById("agent-chat-banner"),
    agentChatOutput: document.getElementById("agent-chat-output"),
    agentChatReply: document.getElementById("agent-chat-reply"),
    agentChatTools: document.getElementById("agent-chat-tools"),
    agentToolTrace: document.getElementById("agent-tool-trace"),
    agentExampleMultistep: document.getElementById("agent-example-multistep")
  };

  function formatDate(isoString) {
    if (!isoString) return "Not available";
    const parsed = new Date(isoString);
    if (Number.isNaN(parsed.getTime())) return String(isoString);
    return parsed.toLocaleDateString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric"
    });
  }

  function formatDateTime(isoString) {
    if (!isoString) return "Not available";
    const parsed = new Date(isoString);
    if (Number.isNaN(parsed.getTime())) return String(isoString);
    return parsed.toLocaleString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit"
    });
  }

  function formatBytes(bytes) {
    const num = Number(bytes);
    if (!Number.isFinite(num) || num < 0) return "Unknown size";
    if (num < 1024) return `${num} B`;
    if (num < 1024 * 1024) return `${(num / 1024).toFixed(1)} KB`;
    return `${(num / (1024 * 1024)).toFixed(2)} MB`;
  }

  function createStatusBadge(status) {
    const badge = document.createElement("span");
    const normalized = String(status || "Pending");
    badge.className = "status-badge";
    if (normalized === "Verified") {
      badge.classList.add("is-verified");
    } else if (normalized === "Rejected") {
      badge.classList.add("is-rejected");
    } else {
      badge.classList.add("is-pending");
    }
    badge.textContent = normalized;
    return badge;
  }

  function showBanner(el, message, tone = "info") {
    el.textContent = message;
    el.className = "notice-banner";
    if (tone === "error") el.classList.add("is-error");
    if (tone === "warning") el.classList.add("is-warning");
    el.hidden = false;
  }

  function hideBanner(el) {
    el.hidden = true;
    el.textContent = "";
  }

  function showFeedback(el, message, tone = "info") {
    el.textContent = message;
    el.className = "feedback-message";
    if (tone === "success") el.classList.add("is-success");
    if (tone === "error") el.classList.add("is-error");
    el.hidden = false;
  }

  function hideFeedback(el) {
    el.hidden = true;
    el.textContent = "";
  }

  function validatePdfFile(file) {
    if (!file) {
      return "Please select a PDF file to upload.";
    }
    const name = (file.name || "").trim().toLowerCase();
    if (!name.endsWith(".pdf")) {
      return "Only .pdf files are accepted.";
    }
    if (file.size <= 0) {
      return "The selected PDF file is empty.";
    }
    if (file.size > MAX_PDF_BYTES) {
      return "File exceeds the 20 MB maximum upload limit.";
    }
    return null;
  }

  async function parseApiError(response, fallbackMessage) {
    try {
      const contentType = response.headers.get("content-type") || "";
      if (contentType.includes("application/json")) {
        const data = await response.json();
        if (typeof data.detail === "string" && data.detail.trim()) {
          return data.detail.trim();
        }
        if (Array.isArray(data.detail) && data.detail.length > 0) {
          const messages = data.detail
            .map((item) => (item && item.msg ? String(item.msg) : ""))
            .filter(Boolean);
          if (messages.length > 0) {
            return messages.join("; ");
          }
        }
      }
    } catch (_) {
      // Fall back to HTTP status explanation below.
    }
    if (response.status === 404 || response.status === 502 || response.status === 503 || response.status === 504) {
      return `${fallbackMessage} (HTTP ${response.status}). Ensure the backend API gateway is running.`;
    }
    return `${fallbackMessage} (HTTP ${response.status}).`;
  }

  async function fetchJson(url, options = {}) {
    const response = await fetch(url, options);
    const contentType = response.headers.get("content-type") || "";
    if (!response.ok) {
      const errMsg = await parseApiError(response, "Request failed");
      const err = new Error(errMsg);
      err.status = response.status;
      throw err;
    }
    if (!contentType.includes("application/json")) {
      const err = new Error("API gateway returned non-JSON content. Backend services may not be running.");
      err.status = 503;
      throw err;
    }
    return response.json();
  }

  function renderEmptyState(container, title, copy, actionLabel, onAction) {
    container.replaceChildren();

    const iconWrap = document.createElement("div");
    iconWrap.className = "empty-state-icon";
    iconWrap.innerHTML =
      '<svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">' +
      '<rect x="5" y="4" width="22" height="24" rx="3" stroke="currentColor" stroke-width="1.75"/>' +
      '<path d="M10 11H22M10 16H20M10 21H16" stroke="currentColor" stroke-width="1.75" stroke-linecap="round"/>' +
      "</svg>";

    const heading = document.createElement("p");
    heading.className = "empty-state-title";
    heading.textContent = title;

    const desc = document.createElement("p");
    desc.className = "empty-state-copy";
    desc.textContent = copy;

    container.append(iconWrap, heading, desc);

    if (actionLabel && typeof onAction === "function") {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-secondary btn-sm";
      btn.textContent = actionLabel;
      btn.addEventListener("click", onAction);
      container.append(btn);
    }

    container.hidden = false;
  }

  function getStoredPasscode() {
    try {
      return sessionStorage.getItem(PASSCODE_STORAGE_KEY) || "";
    } catch (_) {
      return "";
    }
  }

  function setStoredPasscode(code) {
    try {
      if (code) {
        sessionStorage.setItem(PASSCODE_STORAGE_KEY, code);
      } else {
        sessionStorage.removeItem(PASSCODE_STORAGE_KEY);
      }
    } catch (_) {
      // Ignore storage errors if blocked.
    }
  }

  function getReviewerHeaders() {
    const headers = {};
    const passcode = getStoredPasscode();
    if (passcode) {
      headers["X-Reviewer-Passcode"] = passcode;
    }
    return headers;
  }

  function revokePreviewBlobUrl() {
    if (state.reviewer.previewBlobUrl) {
      URL.revokeObjectURL(state.reviewer.previewBlobUrl);
      state.reviewer.previewBlobUrl = null;
    }
    els.pdfPreviewFrame.removeAttribute("src");
    els.previewOpenTab.removeAttribute("href");
    els.previewOpenTab.hidden = true;
  }

  // View Switching
  function switchView(viewName) {
    const isArchive = viewName === "archive";
    state.activeView = isArchive ? "archive" : "reviewer";

    els.tabArchive.classList.toggle("is-active", isArchive);
    els.tabArchive.setAttribute("aria-selected", String(isArchive));
    els.tabReviewer.classList.toggle("is-active", !isArchive);
    els.tabReviewer.setAttribute("aria-selected", String(!isArchive));

    els.viewArchive.hidden = !isArchive;
    els.viewReviewer.hidden = isArchive;

    if (isArchive) {
      revokePreviewBlobUrl();
      loadArchiveExams();
    } else {
      initReviewerQueueView();
    }
  }

  // Student Archive Logic
  function buildArchiveQueryParams() {
    const params = new URLSearchParams();
    const q = els.archiveQ.value.trim();
    const course = els.archiveCourse.value.trim();
    const semester = els.archiveSemester.value.trim();
    const examType = els.archiveType.value.trim();

    if (q) params.set("q", q);
    if (course) params.set("course_code", course);
    if (semester) params.set("semester", semester);
    if (examType) params.set("exam_type", examType);
    return params;
  }

  async function loadArchiveExams() {
    state.archiveLoading = true;
    hideBanner(els.archiveStatusBanner);
    els.archiveResultCount.textContent = "Loading catalog...";

    const params = buildArchiveQueryParams();
    const queryString = params.toString();
    const url = queryString ? `/api/catalog/exams?${queryString}` : "/api/catalog/exams";

    try {
      const data = await fetchJson(url);
      const items = Array.isArray(data.items) ? data.items : [];
      const total = typeof data.total === "number" ? data.total : items.length;
      state.archiveItems = items;
      renderArchiveResults(items, total);
    } catch (err) {
      state.archiveItems = [];
      els.archiveTbody.replaceChildren();
      els.archiveTableWrap.hidden = true;
      els.archiveResultCount.textContent = "Catalog unavailable";
      hideBanner(els.archiveStatusBanner);
      renderEmptyState(
        els.archiveEmptyState,
        "Archive service unavailable",
        `Unable to reach the Student Archive API (${err.message}). Connect the backend API gateway to browse verified course exams.`,
        "Retry",
        () => loadArchiveExams()
      );
    } finally {
      state.archiveLoading = false;
    }
  }

  function renderArchiveResults(items, total) {
    els.archiveTbody.replaceChildren();

    if (items.length === 0) {
      els.archiveTableWrap.hidden = true;
      els.archiveResultCount.textContent = "0 verified exams";

      const hasFilters = Boolean(
        els.archiveQ.value.trim() ||
          els.archiveCourse.value.trim() ||
          els.archiveSemester.value.trim() ||
          els.archiveType.value.trim()
      );

      renderEmptyState(
        els.archiveEmptyState,
        hasFilters ? "No verified exams match your filters" : "No verified exams published yet",
        hasFilters
          ? "Adjust your course code, semester, or keyword filters to broaden the search."
          : "Approved submissions appear here once reviewed and published from the Reviewer Queue.",
        hasFilters ? "Reset filters" : "Submit an exam",
        hasFilters
          ? () => {
              resetArchiveFilters();
            }
          : () => {
              openSubmitExamModal();
            }
      );
      return;
    }

    els.archiveEmptyState.hidden = true;
    els.archiveTableWrap.hidden = false;
    els.archiveResultCount.textContent = `${total} verified ${total === 1 ? "exam" : "exams"}`;

    const fragment = document.createDocumentFragment();
    for (const exam of items) {
      const tr = document.createElement("tr");

      const tdCourse = document.createElement("td");
      tdCourse.className = "cell-course tabular-data";
      tdCourse.setAttribute("data-label", "Course");
      tdCourse.textContent = exam.course_code || "";

      const tdTitle = document.createElement("td");
      tdTitle.className = "cell-title";
      tdTitle.setAttribute("data-label", "Exam title");
      tdTitle.textContent = exam.display_title || "";

      const tdSemester = document.createElement("td");
      tdSemester.className = "cell-nowrap";
      tdSemester.setAttribute("data-label", "Semester");
      tdSemester.textContent = exam.semester || "";

      const tdType = document.createElement("td");
      tdType.className = "cell-nowrap";
      tdType.setAttribute("data-label", "Type");
      tdType.textContent = exam.exam_type || "";

      const tdStatus = document.createElement("td");
      tdStatus.setAttribute("data-label", "Status");
      tdStatus.appendChild(createStatusBadge("Verified"));

      const tdVersion = document.createElement("td");
      tdVersion.className = "tabular-data cell-nowrap";
      tdVersion.setAttribute("data-label", "Version");
      tdVersion.textContent = `v${exam.current_version ?? 1}`;

      const tdPublished = document.createElement("td");
      tdPublished.className = "cell-muted tabular-data cell-nowrap";
      tdPublished.setAttribute("data-label", "Published");
      tdPublished.textContent = formatDate(exam.published_at);

      const tdNote = document.createElement("td");
      tdNote.className = "cell-note";
      tdNote.setAttribute("data-label", "Reviewer note");
      const noteSpan = document.createElement("span");
      noteSpan.className = "note-preview";
      noteSpan.textContent = (exam.reviewer_note || "").trim() || "None";
      tdNote.appendChild(noteSpan);

      const tdActions = document.createElement("td");
      tdActions.className = "col-actions";
      tdActions.setAttribute("data-label", "Actions");
      const actionWrap = document.createElement("div");
      actionWrap.className = "row-actions";

      const inspectBtn = document.createElement("button");
      inspectBtn.type = "button";
      inspectBtn.className = "btn btn-secondary btn-sm";
      inspectBtn.textContent = "Inspect";
      inspectBtn.addEventListener("click", () => openInspectDrawer(exam));

      const downloadLink = document.createElement("a");
      downloadLink.className = "btn btn-text btn-sm";
      downloadLink.href = `/api/catalog/exams/${encodeURIComponent(exam.submission_id)}/download`;
      downloadLink.textContent = "Download";

      actionWrap.append(inspectBtn, downloadLink);
      tdActions.appendChild(actionWrap);

      tr.append(
        tdCourse,
        tdTitle,
        tdSemester,
        tdType,
        tdStatus,
        tdVersion,
        tdPublished,
        tdNote,
        tdActions
      );
      fragment.appendChild(tr);
    }

    els.archiveTbody.appendChild(fragment);
  }

  function resetArchiveFilters() {
    els.archiveFilterForm.reset();
    loadArchiveExams();
  }

  // Student Inspect Drawer
  async function openInspectDrawer(exam) {
    els.drawerTitle.textContent = exam.display_title || "Exam details";
    els.drawerMeta.textContent = `Submission #${exam.submission_id}`;
    els.drawerStatus.replaceChildren(createStatusBadge("Verified"));
    els.drawerCourseSemester.textContent = `${exam.course_code || ""} (${exam.semester || ""})`;
    els.drawerExamType.textContent = exam.exam_type || "";
    els.drawerVersion.textContent = `v${exam.current_version ?? 1}`;
    els.drawerPublished.textContent = formatDateTime(exam.published_at);
    els.drawerReviewerNote.textContent = (exam.reviewer_note || "").trim() || "No reviewer note provided.";

    els.drawerDownloadLatest.href = `/api/catalog/exams/${encodeURIComponent(exam.submission_id)}/download`;
    els.drawerVersionsList.replaceChildren();
    els.drawerVersionsStatus.textContent = "Loading version history...";
    els.drawerVersionsStatus.hidden = false;

    els.inspectDrawerBackdrop.hidden = false;
    document.body.style.overflow = "hidden";
    els.closeInspectDrawer.focus();

    try {
      const data = await fetchJson(`/api/catalog/exams/${encodeURIComponent(exam.submission_id)}/versions`);
      const versions = Array.isArray(data.versions) ? data.versions : [];
      els.drawerVersionsStatus.hidden = true;

      if (versions.length === 0) {
        els.drawerVersionsStatus.textContent = "No version metadata returned.";
        els.drawerVersionsStatus.hidden = false;
        return;
      }

      const sorted = [...versions].sort((a, b) => Number(b.version) - Number(a.version));
      const frag = document.createDocumentFragment();
      for (const ver of sorted) {
        const li = document.createElement("li");
        li.className = "version-item";

        const info = document.createElement("div");
        info.className = "version-info";

        const title = document.createElement("span");
        title.className = "version-title tabular-data";
        const isCurrent = Number(ver.version) === Number(data.current_version ?? exam.current_version);
        title.textContent = isCurrent ? `Version v${ver.version} (Latest)` : `Version v${ver.version}`;

        const meta = document.createElement("span");
        meta.className = "version-meta tabular-data";
        meta.textContent = `${formatDateTime(ver.uploaded_at)}, ${formatBytes(ver.size_bytes)}`;

        info.append(title, meta);

        const link = document.createElement("a");
        link.className = "btn btn-secondary btn-sm";
        link.href = `/api/catalog/exams/${encodeURIComponent(exam.submission_id)}/download?version=${encodeURIComponent(ver.version)}`;
        link.textContent = `Download v${ver.version}`;

        li.append(info, link);
        frag.appendChild(li);
      }

      els.drawerVersionsList.appendChild(frag);
    } catch (err) {
      els.drawerVersionsStatus.textContent = `Could not load version history: ${err.message}`;
      els.drawerVersionsStatus.hidden = false;
    }
  }

  function closeInspectDrawer() {
    els.inspectDrawerBackdrop.hidden = true;
    document.body.style.overflow = "";
  }

  // Submit Exam Modal
  function openSubmitExamModal() {
    hideFeedback(els.submitFeedback);
    els.submitModalBackdrop.hidden = false;
    document.body.style.overflow = "hidden";
    els.subCourseCode.focus();
  }

  function closeSubmitExamModal() {
    els.submitModalBackdrop.hidden = true;
    document.body.style.overflow = "";
  }

  async function handleSubmitExam(event) {
    event.preventDefault();
    hideFeedback(els.submitFeedback);

    const courseCode = els.subCourseCode.value.trim();
    const semester = els.subSemester.value.trim();
    const examType = els.subExamType.value.trim();
    const displayTitle = els.subDisplayTitle.value.trim();
    const file = els.subFile.files && els.subFile.files[0];

    if (!courseCode || !semester || !examType || !displayTitle) {
      showFeedback(els.submitFeedback, "Please fill in course code, semester, exam type, and display title.", "error");
      return;
    }

    const fileError = validatePdfFile(file);
    if (fileError) {
      showFeedback(els.submitFeedback, fileError, "error");
      return;
    }

    const formData = new FormData();
    formData.append("course_code", courseCode);
    formData.append("semester", semester);
    formData.append("exam_type", examType);
    formData.append("display_title", displayTitle);
    formData.append("file", file);

    els.submitExamBtn.disabled = true;
    els.submitExamBtn.textContent = "Uploading PDF...";

    try {
      const response = await fetch("/api/submissions", {
        method: "POST",
        body: formData
      });
      const contentType = response.headers.get("content-type") || "";
      if (!response.ok) {
        const msg = await parseApiError(response, "Submission failed");
        showFeedback(els.submitFeedback, msg, "error");
        return;
      }
      if (!contentType.includes("application/json")) {
        showFeedback(els.submitFeedback, "Submission gateway returned an unexpected response.", "error");
        return;
      }

      const created = await response.json();
      els.submitExamForm.reset();
      showFeedback(
        els.submitFeedback,
        `Submitted successfully as #${created.id} with status ${created.status || "Pending"}. It will appear in the Student Archive after review.`,
        "success"
      );

      if (state.activeView === "reviewer" && state.reviewer.unlocked) {
        loadReviewerSubmissions();
      }
    } catch (err) {
      showFeedback(els.submitFeedback, `Network error while submitting exam: ${err.message}`, "error");
    } finally {
      els.submitExamBtn.disabled = false;
      els.submitExamBtn.textContent = "Submit for review";
    }
  }

  // Reviewer Queue Auth & Loading
  function handleUnauthorizedReviewer(reasonMessage) {
    setStoredPasscode("");
    state.reviewer.unlocked = false;
    state.reviewer.items = [];
    closeWorkbench();
    els.reviewerWorkspace.hidden = true;
    els.reviewerSessionActions.hidden = true;
    els.reviewerUnlockPanel.hidden = false;
    els.reviewerPasscodeInput.value = "";
    if (reasonMessage) {
      els.unlockError.textContent = reasonMessage;
      els.unlockError.hidden = false;
    } else {
      els.unlockError.hidden = true;
    }
  }

  async function initReviewerQueueView() {
    hideBanner(els.reviewerAuthError);
    els.unlockError.hidden = true;

    try {
      const authStatus = await fetchJson("/api/submissions/auth-status");
      const required = Boolean(authStatus.passcode_required);
      state.reviewer.passcodeRequired = required;

      if (!required) {
        state.reviewer.unlocked = true;
        els.reviewerUnlockPanel.hidden = true;
        els.reviewerSessionActions.hidden = true;
        els.reviewerWorkspace.hidden = false;
        await Promise.all([loadReviewerSubmissions(), loadReviewRequests()]);
        return;
      }

      const storedPasscode = getStoredPasscode();
      if (!storedPasscode) {
        handleUnauthorizedReviewer("");
        return;
      }

      state.reviewer.unlocked = true;
      els.reviewerUnlockPanel.hidden = true;
      els.reviewerSessionActions.hidden = false;
      els.reviewerWorkspace.hidden = false;
      await Promise.all([loadReviewerSubmissions(), loadReviewRequests()]);
    } catch (err) {
      els.reviewerUnlockPanel.hidden = true;
      els.reviewerWorkspace.hidden = true;
      els.reviewerSessionActions.hidden = true;
      showBanner(
        els.reviewerAuthError,
        `Unable to reach the Submission Review service. ${err.message}`,
        "warning"
      );
    }
  }

  async function handlePasscodeUnlock(event) {
    event.preventDefault();
    els.unlockError.hidden = true;

    const passcode = els.reviewerPasscodeInput.value;
    if (!passcode) {
      els.unlockError.textContent = "Please enter the reviewer passcode.";
      els.unlockError.hidden = false;
      return;
    }

    els.unlockSubmitBtn.disabled = true;
    els.unlockSubmitBtn.textContent = "Verifying...";

    try {
      const response = await fetch("/api/submissions/verify-passcode", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ passcode })
      });

      if (response.status === 401) {
        els.unlockError.textContent = "Invalid reviewer passcode.";
        els.unlockError.hidden = false;
        return;
      }

      if (!response.ok) {
        els.unlockError.textContent = await parseApiError(response, "Passcode verification failed");
        els.unlockError.hidden = false;
        return;
      }

      setStoredPasscode(passcode);
      state.reviewer.unlocked = true;
      els.reviewerPasscodeInput.value = "";
      els.reviewerUnlockPanel.hidden = true;
      els.reviewerSessionActions.hidden = false;
      els.reviewerWorkspace.hidden = false;
      await Promise.all([loadReviewerSubmissions(), loadReviewRequests()]);
    } catch (err) {
      els.unlockError.textContent = `Could not verify passcode: ${err.message}`;
      els.unlockError.hidden = false;
    } finally {
      els.unlockSubmitBtn.disabled = false;
      els.unlockSubmitBtn.textContent = "Unlock queue";
    }
  }

  function buildReviewerQueryParams() {
    const params = new URLSearchParams();
    const status = state.reviewer.statusFilter;
    const course = els.revFilterCourse.value.trim();
    const semester = els.revFilterSemester.value.trim();
    const examType = els.revFilterType.value.trim();

    if (status) params.set("status", status);
    if (course) params.set("course_code", course);
    if (semester) params.set("semester", semester);
    if (examType) params.set("exam_type", examType);
    return params;
  }

  async function loadReviewerSubmissions() {
    hideBanner(els.reviewerStatusBanner);
    els.reviewerResultCount.textContent = "Loading submissions...";

    const params = buildReviewerQueryParams();
    const qs = params.toString();
    const url = qs ? `/api/submissions?${qs}` : "/api/submissions";

    try {
      const data = await fetchJson(url, { headers: getReviewerHeaders() });
      const items = Array.isArray(data.items) ? data.items : [];
      const total = typeof data.total === "number" ? data.total : items.length;
      state.reviewer.items = items;
      renderReviewerQueue(items, total);

      if (state.reviewer.selectedId !== null) {
        const refreshed = items.find((item) => item.id === state.reviewer.selectedId);
        if (refreshed) {
          state.reviewer.selectedSubmission = refreshed;
          populateWorkbenchFields(refreshed);
        }
      }
    } catch (err) {
      if (err.status === 401) {
        handleUnauthorizedReviewer("Session expired or invalid passcode. Enter passcode to continue.");
        return;
      }
      state.reviewer.items = [];
      els.reviewerTbody.replaceChildren();
      els.reviewerTableWrap.hidden = true;
      els.reviewerResultCount.textContent = "Queue unavailable";
      hideBanner(els.reviewerStatusBanner);
      renderEmptyState(
        els.reviewerEmptyState,
        "Reviewer queue unavailable",
        `Unable to load submissions (${err.message}). Check that the submission review service is online and retry.`,
        "Retry",
        () => loadReviewerSubmissions()
      );
    }
  }

  function renderReviewerQueue(items, total) {
    els.reviewerTbody.replaceChildren();

    if (items.length === 0) {
      els.reviewerTableWrap.hidden = true;
      els.reviewerResultCount.textContent = "0 submissions";
      renderEmptyState(
        els.reviewerEmptyState,
        "No submissions found",
        "Try selecting a different status filter or clearing course and semester filters.",
        "Show all submissions",
        () => {
          setReviewerStatusFilter("");
          els.reviewerFilterForm.reset();
          loadReviewerSubmissions();
        }
      );
      return;
    }

    els.reviewerEmptyState.hidden = true;
    els.reviewerTableWrap.hidden = false;
    els.reviewerResultCount.textContent = `${total} ${total === 1 ? "submission" : "submissions"}`;

    const fragment = document.createDocumentFragment();
    for (const sub of items) {
      const tr = document.createElement("tr");
      if (sub.id === state.reviewer.selectedId) {
        tr.classList.add("is-selected");
      }

      const tdId = document.createElement("td");
      tdId.className = "tabular-data cell-muted";
      tdId.setAttribute("data-label", "ID");
      tdId.textContent = `#${sub.id}`;

      const tdCourse = document.createElement("td");
      tdCourse.className = "cell-course tabular-data";
      tdCourse.setAttribute("data-label", "Course");
      tdCourse.textContent = sub.course_code || "";

      const tdTitle = document.createElement("td");
      tdTitle.className = "cell-title";
      tdTitle.setAttribute("data-label", "Exam title");
      tdTitle.textContent = sub.display_title || "";

      const tdSemester = document.createElement("td");
      tdSemester.className = "cell-nowrap";
      tdSemester.setAttribute("data-label", "Semester");
      tdSemester.textContent = sub.semester || "";

      const tdType = document.createElement("td");
      tdType.className = "cell-nowrap";
      tdType.setAttribute("data-label", "Type");
      tdType.textContent = sub.exam_type || "";

      const tdStatus = document.createElement("td");
      tdStatus.setAttribute("data-label", "Status");
      tdStatus.appendChild(createStatusBadge(sub.status));

      const tdVersion = document.createElement("td");
      tdVersion.className = "tabular-data cell-nowrap";
      tdVersion.setAttribute("data-label", "Version");
      tdVersion.textContent = `v${sub.current_version ?? 1}`;

      const tdUpdated = document.createElement("td");
      tdUpdated.className = "cell-muted tabular-data cell-nowrap";
      tdUpdated.setAttribute("data-label", "Updated");
      tdUpdated.textContent = formatDateTime(sub.updated_at);

      const tdAction = document.createElement("td");
      tdAction.className = "col-actions";
      tdAction.setAttribute("data-label", "Review");
      const openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.className = "btn btn-secondary btn-sm";
      openBtn.textContent = sub.id === state.reviewer.selectedId ? "Inspecting" : "Open workbench";
      openBtn.addEventListener("click", () => openReviewWorkbench(sub));
      tdAction.appendChild(openBtn);

      tr.append(
        tdId,
        tdCourse,
        tdTitle,
        tdSemester,
        tdType,
        tdStatus,
        tdVersion,
        tdUpdated,
        tdAction
      );
      fragment.appendChild(tr);
    }

    els.reviewerTbody.appendChild(fragment);
  }

  // AI Agent Review Requests (Reviewer Queue)
  async function loadReviewRequests() {
    if (!els.reviewRequestsTbody) return;
    hideBanner(els.reviewRequestsBanner);
    els.reviewRequestsCount.textContent = "Loading requests...";

    try {
      const data = await fetchJson("/api/submissions/review-requests", {
        headers: getReviewerHeaders()
      });
      const items = Array.isArray(data.items) ? data.items : [];
      const total = typeof data.total === "number" ? data.total : items.length;
      renderReviewRequests(items, total);
    } catch (err) {
      if (err.status === 401) {
        handleUnauthorizedReviewer("Session expired or invalid passcode. Enter passcode to continue.");
        return;
      }
      els.reviewRequestsTbody.replaceChildren();
      els.reviewRequestsTableWrap.hidden = true;
      els.reviewRequestsCount.textContent = "Unavailable";
      showBanner(
        els.reviewRequestsBanner,
        `Unable to load AI review requests (${err.message}).`,
        "error"
      );
    }
  }

  function renderReviewRequests(items, total) {
    els.reviewRequestsTbody.replaceChildren();
    const openCount = items.filter((item) => item.status === "Open").length;

    if (items.length === 0) {
      els.reviewRequestsTableWrap.hidden = true;
      els.reviewRequestsCount.textContent = "0 requests";
      renderEmptyState(
        els.reviewRequestsEmpty,
        "No AI review requests yet",
        "Requests submitted by students or AI agents via MCP request_solution_review appear here for human verification."
      );
      return;
    }

    els.reviewRequestsEmpty.hidden = true;
    els.reviewRequestsTableWrap.hidden = false;
    els.reviewRequestsCount.textContent = `${openCount} open / ${total} total`;

    const fragment = document.createDocumentFragment();
    for (const req of items) {
      const tr = document.createElement("tr");

      const tdSub = document.createElement("td");
      tdSub.className = "tabular-data cell-nowrap";
      tdSub.setAttribute("data-label", "Submission");
      const subLabel = req.course_code
        ? `#${req.submission_id} (${req.course_code})`
        : `#${req.submission_id}`;
      tdSub.textContent = subLabel;

      const tdClient = document.createElement("td");
      tdClient.className = "tabular-data cell-nowrap";
      tdClient.setAttribute("data-label", "Requested by");
      tdClient.textContent = req.requested_by || "";

      const tdMsg = document.createElement("td");
      tdMsg.className = "cell-title";
      tdMsg.setAttribute("data-label", "Message");
      tdMsg.textContent = req.message || "";
      if (req.resolution_note) {
        const noteEl = document.createElement("div");
        noteEl.className = "cell-muted";
        noteEl.textContent = `Resolution: ${req.resolution_note}`;
        tdMsg.appendChild(noteEl);
      }

      const tdStatus = document.createElement("td");
      tdStatus.setAttribute("data-label", "Status");
      const badge = document.createElement("span");
      badge.className =
        req.status === "Resolved"
          ? "status-badge is-verified"
          : "status-badge is-pending";
      badge.textContent = req.status || "Open";
      tdStatus.appendChild(badge);

      const tdCreated = document.createElement("td");
      tdCreated.className = "cell-muted tabular-data cell-nowrap";
      tdCreated.setAttribute("data-label", "Created");
      tdCreated.textContent = formatDateTime(req.created_at);

      const tdAction = document.createElement("td");
      tdAction.className = "col-actions";
      tdAction.setAttribute("data-label", "Action");

      const controls = document.createElement("div");
      controls.className = "review-req-resolve";

      if (req.status === "Open") {
        const noteInput = document.createElement("input");
        noteInput.type = "text";
        noteInput.className = "review-req-note-input";
        noteInput.maxLength = 1000;
        noteInput.placeholder = "Resolution note (optional)";
        noteInput.setAttribute("aria-label", `Resolution note for request #${req.id}`);

        const resolveBtn = document.createElement("button");
        resolveBtn.type = "button";
        resolveBtn.className = "btn btn-secondary btn-sm";
        resolveBtn.textContent = "Mark resolved";
        resolveBtn.addEventListener("click", () =>
          handleResolveReviewRequest(req.id, "Resolved", noteInput.value, resolveBtn)
        );
        controls.append(noteInput, resolveBtn);
      } else {
        const reopenBtn = document.createElement("button");
        reopenBtn.type = "button";
        reopenBtn.className = "btn btn-text btn-sm";
        reopenBtn.textContent = "Reopen";
        reopenBtn.addEventListener("click", () =>
          handleResolveReviewRequest(req.id, "Open", req.resolution_note || "", reopenBtn)
        );
        controls.appendChild(reopenBtn);
      }

      tdAction.appendChild(controls);
      tr.append(tdSub, tdClient, tdMsg, tdStatus, tdCreated, tdAction);
      fragment.appendChild(tr);
    }

    els.reviewRequestsTbody.appendChild(fragment);
  }

  async function handleResolveReviewRequest(requestId, targetStatus, resolutionNote, buttonEl) {
    hideBanner(els.reviewRequestsBanner);
    const originalText = buttonEl.textContent;
    buttonEl.disabled = true;
    buttonEl.textContent = "Saving...";

    try {
      await fetchJson(`/api/submissions/review-requests/${encodeURIComponent(requestId)}`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          ...getReviewerHeaders()
        },
        body: JSON.stringify({
          status: targetStatus,
          resolution_note: (resolutionNote || "").trim()
        })
      });
      await loadReviewRequests();
    } catch (err) {
      if (err.status === 401) {
        handleUnauthorizedReviewer("Session expired or invalid passcode. Enter passcode to continue.");
        return;
      }
      showBanner(
        els.reviewRequestsBanner,
        `Could not update review request #${requestId}: ${err.message}`,
        "error"
      );
      buttonEl.disabled = false;
      buttonEl.textContent = originalText;
    }
  }

  // Optional In-App AI Agent
  async function initOptionalAgentPanel() {
    if (!els.agentChatPanel) return;
    try {
      const status = await fetchJson("/agent/status");
      if (status && status.enabled) {
        els.agentChatPanel.hidden = false;
        const providerPart = status.provider ? `${status.provider} / ` : "";
        els.agentModelLabel.textContent = status.model
          ? `MCP Agent (${providerPart}${status.model})`
          : "MCP connected";
      }
    } catch (_) {
      // Keep panel hidden if mcp-service or agent is disabled/offline.
    }
  }

  async function handleAgentChatSubmit(event) {
    event.preventDefault();
    const message = els.agentChatInput.value.trim();
    if (!message) return;

    hideBanner(els.agentChatBanner);
    els.agentChatSubmit.disabled = true;
    els.agentChatSubmit.textContent = "Thinking...";

    try {
      const data = await fetchJson("/agent/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message })
      });
      els.agentChatReply.textContent = data.reply || "Done.";
      const discovered = Array.isArray(data.discovered_tools) ? data.discovered_tools : [];
      const used = Array.isArray(data.tools_used) ? data.tools_used : [];
      const trace = Array.isArray(data.tool_trace) ? data.tool_trace : [];

      if (discovered.length > 0 || used.length > 0) {
        const parts = [];
        if (discovered.length > 0) {
          parts.push(`Discovered via MCP: ${discovered.join(", ")}`);
        }
        if (used.length > 0) {
          parts.push(`Called (${used.length}): ${used.join(" -> ")}`);
        }
        els.agentChatTools.textContent = parts.join(" | ");
        els.agentChatTools.hidden = false;
      } else {
        els.agentChatTools.hidden = true;
      }

      if (els.agentToolTrace) {
        els.agentToolTrace.replaceChildren();
        if (trace.length > 0) {
          for (const step of trace) {
            const li = document.createElement("li");
            li.className = "agent-trace-item tabular-data";
            const head = document.createElement("div");
            head.className = "agent-trace-head";
            head.textContent = `Step ${step.step}: ${step.tool}(${JSON.stringify(step.arguments || {})}) [${step.status}]`;
            const detail = document.createElement("div");
            detail.className = "cell-muted";
            detail.textContent = step.result_summary || "";
            li.append(head, detail);
            els.agentToolTrace.appendChild(li);
          }
          els.agentToolTrace.hidden = false;
        } else {
          els.agentToolTrace.hidden = true;
        }
      }
      els.agentChatOutput.hidden = false;
    } catch (err) {
      showBanner(els.agentChatBanner, `Assistant error: ${err.message}`, "error");
    } finally {
      els.agentChatSubmit.disabled = false;
      els.agentChatSubmit.textContent = "Ask";
    }
  }

  function setReviewerStatusFilter(status) {
    state.reviewer.statusFilter = status;
    const buttons = els.reviewerStatusTabs.querySelectorAll(".segment-btn");
    buttons.forEach((btn) => {
      const active = (btn.dataset.status || "") === status;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    });
  }

  // Review Workbench
  function populateWorkbenchFields(sub) {
    els.workbenchHeading.textContent = `Reviewing #${sub.id}: ${sub.display_title || ""}`;
    els.workbenchSubtitle.textContent = `${sub.course_code || ""} (${sub.semester || ""})`;
    els.wbStatusCell.replaceChildren(createStatusBadge(sub.status));
    els.wbObjectKey.textContent = sub.object_key || "";
    els.wbCurrentVersion.textContent = `v${sub.current_version ?? 1}`;
    els.wbSemester.textContent = sub.semester || "";

    els.wbCourseCode.value = sub.course_code || "";
    els.wbExamType.querySelectorAll('option[data-custom-exam-type="true"]').forEach((opt) => {
      opt.remove();
    });
    const examType = (sub.exam_type || "Midterm").trim() || "Midterm";
    const hasExamTypeOption = Array.from(els.wbExamType.options).some(
      (opt) => opt.value === examType
    );
    if (!hasExamTypeOption) {
      const customOption = document.createElement("option");
      customOption.value = examType;
      customOption.textContent = examType;
      customOption.dataset.customExamType = "true";
      els.wbExamType.appendChild(customOption);
    }
    els.wbExamType.value = examType;
    els.wbDisplayTitle.value = sub.display_title || "";
    els.wbReviewerNote.value = sub.reviewer_note || "";
  }

  async function openReviewWorkbench(sub) {
    state.reviewer.selectedId = sub.id;
    state.reviewer.selectedSubmission = sub;
    hideFeedback(els.wbActionFeedback);
    hideFeedback(els.revisionFeedback);
    hideBanner(els.previewErrorBanner);
    els.revisionUploadForm.reset();

    populateWorkbenchFields(sub);
    els.reviewWorkbench.hidden = false;
    renderReviewerQueue(state.reviewer.items, state.reviewer.items.length);

    els.reviewWorkbench.scrollIntoView({ behavior: "smooth", block: "nearest" });

    await loadSubmissionVersionsAndPreview(sub.id, sub.current_version);
  }

  function closeWorkbench() {
    state.reviewer.selectedId = null;
    state.reviewer.selectedSubmission = null;
    state.reviewer.versions = [];
    revokePreviewBlobUrl();
    els.reviewWorkbench.hidden = true;
    renderReviewerQueue(state.reviewer.items, state.reviewer.items.length);
  }

  async function loadSubmissionVersionsAndPreview(submissionId, targetVersion) {
    els.previewVersionSelect.replaceChildren();
    hideBanner(els.previewErrorBanner);

    try {
      const data = await fetchJson(`/api/submissions/${encodeURIComponent(submissionId)}/versions`, {
        headers: getReviewerHeaders()
      });
      const versions = Array.isArray(data.versions) ? data.versions : [];
      state.reviewer.versions = versions;

      const sorted = [...versions].sort((a, b) => Number(b.version) - Number(a.version));
      const latestVersion = Number(data.current_version ?? targetVersion ?? 1);

      if (sorted.length === 0) {
        const opt = document.createElement("option");
        opt.value = String(latestVersion);
        opt.textContent = `v${latestVersion}`;
        els.previewVersionSelect.appendChild(opt);
      } else {
        for (const ver of sorted) {
          const opt = document.createElement("option");
          opt.value = String(ver.version);
          const suffix = Number(ver.version) === latestVersion ? " (Latest)" : "";
          opt.textContent = `v${ver.version}${suffix}, ${formatBytes(ver.size_bytes)}`;
          els.previewVersionSelect.appendChild(opt);
        }
      }

      const desiredVersion = targetVersion ?? latestVersion;
      els.previewVersionSelect.value = String(desiredVersion);
      await loadSubmissionPreview(submissionId, desiredVersion);
    } catch (err) {
      if (err.status === 401) {
        handleUnauthorizedReviewer("Session expired or invalid passcode. Enter passcode to continue.");
        return;
      }
      showBanner(els.previewErrorBanner, `Unable to load version history: ${err.message}`, "error");
    }
  }

  async function loadSubmissionPreview(submissionId, version) {
    const requestToken = ++state.reviewer.previewRequestCounter;
    hideBanner(els.previewErrorBanner);
    els.previewLoading.hidden = false;

    const query = version ? `?version=${encodeURIComponent(version)}` : "";
    const url = `/api/submissions/${encodeURIComponent(submissionId)}/preview${query}`;

    try {
      const response = await fetch(url, { headers: getReviewerHeaders() });
      if (requestToken !== state.reviewer.previewRequestCounter) return;

      if (response.status === 401) {
        handleUnauthorizedReviewer("Session expired or invalid passcode. Enter passcode to continue.");
        return;
      }

      if (!response.ok) {
        const msg = await parseApiError(response, "Unable to preview PDF");
        revokePreviewBlobUrl();
        showBanner(els.previewErrorBanner, msg, "error");
        return;
      }

      const blob = await response.blob();
      if (requestToken !== state.reviewer.previewRequestCounter) return;

      revokePreviewBlobUrl();
      const objectUrl = URL.createObjectURL(blob);
      state.reviewer.previewBlobUrl = objectUrl;
      els.pdfPreviewFrame.src = objectUrl;
      els.previewOpenTab.href = objectUrl;
      els.previewOpenTab.hidden = false;
    } catch (err) {
      if (requestToken !== state.reviewer.previewRequestCounter) return;
      revokePreviewBlobUrl();
      showBanner(els.previewErrorBanner, `Preview error: ${err.message}`, "error");
    } finally {
      if (requestToken === state.reviewer.previewRequestCounter) {
        els.previewLoading.hidden = true;
      }
    }
  }

  async function handleModerationAction(targetStatus) {
    const sub = state.reviewer.selectedSubmission;
    if (!sub) return;

    hideFeedback(els.wbActionFeedback);

    const courseCode = els.wbCourseCode.value.trim();
    const examType = els.wbExamType.value.trim();
    const displayTitle = els.wbDisplayTitle.value.trim();
    const reviewerNote = els.wbReviewerNote.value;

    if (!courseCode || !examType || !displayTitle) {
      showFeedback(els.wbActionFeedback, "Course code, exam type, and display title cannot be empty.", "error");
      return;
    }

    setModerationButtonsDisabled(true);

    try {
      const payload = {
        course_code: courseCode,
        exam_type: examType,
        display_title: displayTitle,
        reviewer_note: reviewerNote,
        status: targetStatus
      };

      const updated = await fetchJson(`/api/submissions/${encodeURIComponent(sub.id)}`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          ...getReviewerHeaders()
        },
        body: JSON.stringify(payload)
      });

      state.reviewer.selectedSubmission = updated;
      populateWorkbenchFields(updated);
      showFeedback(
        els.wbActionFeedback,
        `Saved submission #${updated.id} with status ${updated.status}.`,
        "success"
      );

      await loadReviewerSubmissions();
    } catch (err) {
      if (err.status === 401) {
        handleUnauthorizedReviewer("Session expired or invalid passcode. Enter passcode to continue.");
        return;
      }
      showFeedback(els.wbActionFeedback, `Could not update submission: ${err.message}`, "error");
    } finally {
      setModerationButtonsDisabled(false);
    }
  }

  function setModerationButtonsDisabled(disabled) {
    els.btnApprove.disabled = disabled;
    els.btnKeepPending.disabled = disabled;
    els.btnReject.disabled = disabled;
  }

  async function handleRevisionUpload(event) {
    event.preventDefault();
    const sub = state.reviewer.selectedSubmission;
    if (!sub) return;

    hideFeedback(els.revisionFeedback);
    const file = els.revisionFileInput.files && els.revisionFileInput.files[0];
    const fileError = validatePdfFile(file);
    if (fileError) {
      showFeedback(els.revisionFeedback, fileError, "error");
      return;
    }

    const formData = new FormData();
    formData.append("file", file);

    els.btnUploadRevision.disabled = true;
    els.btnUploadRevision.textContent = "Uploading...";

    try {
      const response = await fetch(`/api/submissions/${encodeURIComponent(sub.id)}/revisions`, {
        method: "POST",
        headers: getReviewerHeaders(),
        body: formData
      });

      if (response.status === 401) {
        handleUnauthorizedReviewer("Session expired or invalid passcode. Enter passcode to continue.");
        return;
      }

      if (!response.ok) {
        const msg = await parseApiError(response, "Revision upload failed");
        showFeedback(els.revisionFeedback, msg, "error");
        return;
      }

      const updated = await response.json();
      state.reviewer.selectedSubmission = updated;
      populateWorkbenchFields(updated);
      els.revisionUploadForm.reset();

      showFeedback(
        els.revisionFeedback,
        `Uploaded revision v${updated.current_version} for ${updated.object_key}.`,
        "success"
      );

      await loadReviewerSubmissions();
      await loadSubmissionVersionsAndPreview(updated.id, updated.current_version);
    } catch (err) {
      showFeedback(els.revisionFeedback, `Upload error: ${err.message}`, "error");
    } finally {
      els.btnUploadRevision.disabled = false;
      els.btnUploadRevision.textContent = "Upload revision";
    }
  }

  // Event Wiring
  function bindEvents() {
    window.addEventListener(
      "scroll",
      () => {
        document.body.classList.toggle("is-scrolled", window.scrollY > 4);
      },
      { passive: true }
    );

    window.addEventListener("beforeunload", () => {
      revokePreviewBlobUrl();
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        if (!els.submitModalBackdrop.hidden) {
          closeSubmitExamModal();
        } else if (!els.inspectDrawerBackdrop.hidden) {
          closeInspectDrawer();
        }
      }
    });

    els.brandLink.addEventListener("click", (event) => {
      event.preventDefault();
      switchView("archive");
    });

    els.tabArchive.addEventListener("click", () => switchView("archive"));
    els.tabReviewer.addEventListener("click", () => switchView("reviewer"));

    // Archive filters
    els.archiveFilterForm.addEventListener("submit", (event) => {
      event.preventDefault();
      loadArchiveExams();
    });
    els.archiveType.addEventListener("change", () => loadArchiveExams());
    els.archiveResetBtn.addEventListener("click", () => resetArchiveFilters());

    // Submit Exam Modal
    els.openSubmitModal.addEventListener("click", openSubmitExamModal);
    els.closeSubmitModal.addEventListener("click", closeSubmitExamModal);
    els.cancelSubmitModal.addEventListener("click", closeSubmitExamModal);
    els.submitModalBackdrop.addEventListener("click", (event) => {
      if (event.target === els.submitModalBackdrop) {
        closeSubmitExamModal();
      }
    });
    els.submitExamForm.addEventListener("submit", handleSubmitExam);

    // Inspect Drawer
    els.closeInspectDrawer.addEventListener("click", closeInspectDrawer);
    els.inspectDrawerBackdrop.addEventListener("click", (event) => {
      if (event.target === els.inspectDrawerBackdrop) {
        closeInspectDrawer();
      }
    });

    // Reviewer Queue Auth & Filters
    els.reviewerUnlockForm.addEventListener("submit", handlePasscodeUnlock);
    els.lockSessionBtn.addEventListener("click", () => {
      handleUnauthorizedReviewer("");
    });

    els.reviewerStatusTabs.addEventListener("click", (event) => {
      const btn = event.target.closest(".segment-btn");
      if (!btn) return;
      setReviewerStatusFilter(btn.dataset.status || "");
      loadReviewerSubmissions();
    });

    els.reviewerFilterForm.addEventListener("submit", (event) => {
      event.preventDefault();
      loadReviewerSubmissions();
    });
    els.revFilterType.addEventListener("change", () => loadReviewerSubmissions());
    els.revResetBtn.addEventListener("click", () => {
      setReviewerStatusFilter("");
      els.reviewerFilterForm.reset();
      loadReviewerSubmissions();
    });

    // Review Workbench
    els.closeWorkbenchBtn.addEventListener("click", closeWorkbench);
    els.previewVersionSelect.addEventListener("change", () => {
      const sub = state.reviewer.selectedSubmission;
      if (!sub) return;
      const version = Number(els.previewVersionSelect.value) || sub.current_version;
      loadSubmissionPreview(sub.id, version);
    });

    els.btnApprove.addEventListener("click", () => handleModerationAction("Verified"));
    els.btnKeepPending.addEventListener("click", () => handleModerationAction("Pending"));
    els.btnReject.addEventListener("click", () => handleModerationAction("Rejected"));
    els.revisionUploadForm.addEventListener("submit", handleRevisionUpload);

    if (els.agentChatForm) {
      els.agentChatForm.addEventListener("submit", handleAgentChatSubmit);
    }
    if (els.agentExampleMultistep) {
      els.agentExampleMultistep.addEventListener("click", () => {
        els.agentChatInput.value =
          "Search verified CSE363 exams, check the status of the top match, and request a human review to verify Question 2.";
        els.agentChatInput.focus();
      });
    }
  }

  // Initialize
  bindEvents();
  loadArchiveExams();
  initOptionalAgentPanel();
})();
