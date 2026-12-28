(function () {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

  async function api(path, options = {}) {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
    return body;
  }

  const STEP_TITLES = {
    table_creation: "Paradigm tables",
    closed_class_inventories: "Closed-class inventories",
    open_class_words: "Individual words",
    paradigms: "Paradigms (Phase 3)",
    exercises: "Exercises (Phase 3)",
  };
  let activeStepKey = null;

  function activateStep(stepKey, steps) {
    activeStepKey = stepKey;
    document.querySelectorAll(".wi-step-tab").forEach((tab) => {
      const isActive = tab.dataset.stepTab === stepKey;
      tab.classList.toggle("is-active", isActive);
      tab.setAttribute("aria-selected", String(isActive));
    });
    document.querySelectorAll(".wi-tabpanel").forEach((panel) => {
      panel.hidden = panel.id !== `wiTab-${stepKey}`;
    });
    if (stepKey === "paradigms") loadPhase3Words();
    if (stepKey === "exercises") loadPhase5Words();
    void steps;
  }

  // One-line step tabs: done ✓ / current / locked 🔒 (reason in tooltip on
  // click). No Proceed buttons — steps complete automatically when their
  // derived gates are satisfied; steps 3-5 are endless by design and only
  // need unlocking, never "finishing".
  function renderSequence(steps) {
    $("#wiSequence").innerHTML = steps.map((s, i) => {
      const title = STEP_TITLES[s.step_key] || s.step_key;
      const locked = !s.done && !s.unlocked;
      const pill = s.done
        ? `<span class="pill ${s.status === "overridden" ? "warn" : "ok"}">done ✓</span>`
        : locked ? `<span class="pill grey">🔒 locked</span>`
        : s.can_proceed ? `<span class="pill info">ready ✓</span>`
        : `<span class="pill grey">in progress</span>`;
      const tip = locked || (s.unlocked && !s.done && !s.can_proceed)
        ? ` data-tip="${esc(s.blocking_reason || "Locked by previous step")}"`
        : "";
      return `<button type="button" role="tab" class="wi-step-tab${s.done ? " done" : ""}${locked ? " locked" : ""}" data-step-tab="${esc(s.step_key)}" data-unlocked="${s.unlocked || s.done ? "1" : ""}"${tip} aria-selected="false">
        <span class="n">${s.done ? "✓" : i + 1}</span>
        <span class="wi-step-label">${esc(title)}</span>
        ${pill}
      </button>`;
    }).join(`<span class="wi-step-arrow" aria-hidden="true">›</span>`);
    document.querySelectorAll("[data-step-tab]").forEach((tab) =>
      tab.addEventListener("click", () => {
        if (!tab.dataset.unlocked) return; // locked: document handler shows the tooltip
        activateStep(tab.dataset.stepTab, steps);
      }));
    const current = steps.find((s) => !s.done && s.unlocked) || steps[0];
    if (current && (!activeStepKey || !steps.some((s) => s.step_key === activeStepKey && (s.done || s.unlocked)))) {
      activateStep(current.step_key, steps);
    } else if (activeStepKey) {
      activateStep(activeStepKey, steps);
    }
  }

  function setStatus(msg) { const el = $("#wiStatus"); if (el) el.textContent = msg; }

  async function loadProfileLanguages() {
    const select = $("#wiProfileLanguage");
    if (!select) return;
    const { languages } = await api("/api/admin/word-ingestion/languages");
    select.innerHTML = languages.map((language) =>
      `<option value="${esc(language.id)}">${esc(language.name)} (${esc(language.code)})</option>`
    ).join("");
    await loadLanguageProfile();
  }

  async function loadLanguageProfile() {
    const languageId = $("#wiProfileLanguage")?.value;
    if (!languageId) return;
    const msg = $("#wiProfileMsg");
    if (msg) msg.textContent = "Loading…";
    try {
      const data = await api(`/api/admin/word-ingestion/language-profiles/${encodeURIComponent(languageId)}`);
      $("#wiProfileJson").value = JSON.stringify(data.profile || data.normalized, null, 2);
      if (msg) msg.textContent = data.profile ? "Profile loaded." : "No saved profile; showing generic defaults.";
    } catch (error) { if (msg) msg.textContent = error.message; }
  }

  async function saveLanguageProfile() {
    const msg = $("#wiProfileMsg");
    try {
      const payload = JSON.parse($("#wiProfileJson").value);
      await api(`/api/admin/word-ingestion/language-profiles/${encodeURIComponent($("#wiProfileLanguage").value)}`, {
        method: "PUT", body: JSON.stringify(payload),
      });
      if (msg) msg.textContent = "Profile saved.";
    } catch (error) { if (msg) msg.textContent = error.message; }
  }

  function ruleStatus(r) {
    if (r.status === "blocked_no_blueprint_rows") return `<span class="pill warn">blocked — no blueprint rows</span>`;
    if (r.status === "no_template") return `<span class="pill bad">no template</span>`;
    if (r.mismatches && r.mismatches.length) return `<span class="pill bad">label mismatch</span>`;
    if (r.missing.length === 0) return `<span class="pill ok">populated ✓</span>`;
    return `<span class="pill info">ready — ${r.missing.length} to create</span>`;
  }

  let lastReport = null;

  function renderRules(data) {
    lastReport = data;
    const s = data.summary;
    $("#wiSummary").innerHTML = [
      [s.rules_considered, "rules"],
      [s.rules_ready, "ready"],
      [s.blocked_no_blueprint_rows, "blocked"],
      [s.rows_expected, "rows expected"],
      [s.rows_existing, "rows populated"],
      [s.rows_missing, "rows missing"],
      [s.rows_created, "created this run"],
    ].map(([n, label]) => `<div class="stat"><b>${n}</b><span>${label}</span></div>`).join("");

    const filter = document.querySelector("#wiFilterChips button.is-active")?.dataset.filter || "";
    const search = $("#wiSearch").value.trim().toLowerCase();
    const rows = data.rules.filter((r) => {
      if (search && !r.rule_name.toLowerCase().includes(search)) return false;
      if (!filter) return true;
      if (filter === "missing") return r.missing.length > 0;
      if (filter === "complete") return r.status === "ready" && r.missing.length === 0;
      return r.status === filter;
    });
    $("#wiRulesBody").innerHTML = rows.length ? rows.map((r) => {
      const pct = r.expected_count ? Math.round((r.existing_count / r.expected_count) * 100) : 0;
      const barCls = r.missing.length === 0 && r.expected_count ? "" : (r.existing_count ? "partial" : "");
      return `<tr>
      <td><strong>${esc(r.rule_name)}</strong>${r.first_lesson_name ? `<br><span class="small muted">Lesson ${esc(r.first_lesson_order)} · ${esc(r.first_lesson_name)} · step ${esc(r.first_step_number)}</span>` : `<br><span class="small muted">no linked lesson</span>`}</td>
      <td>${esc(r.category_slug || "—")}</td>
      <td>${esc(r.mode || "—")}</td>
      <td class="num">${r.expected_count}</td>
      <td class="num">${r.existing_count}</td>
      <td>${r.expected_count ? `<div class="progbar"><i class="${barCls}" style="width:${pct}%"></i></div> <span class="small muted">${pct}%</span>` : `<span class="muted">—</span>`}</td>
      <td>${r.missing.length ? esc(r.missing.map((m) => m.label).join(", ")) : "—"}</td>
      <td class="num">${r.linked_step_count}</td>
      <td>${ruleStatus(r)}</td>
    </tr>`;
    }).join("") : `<tr><td colspan="9"><div class="empty">No rules match the filter.</div></td></tr>`;
  }

  // Audit runs automatically on load and after any change (ensure / sequence
  // actions); search and filter chips only re-render the cached report.
  async function loadTables() {
    try {
      const data = await api("/api/admin/word-ingestion/tables/status");
      renderRules(data);
      return data;
    } catch (e) { setStatus(e.message); }
  }

  function applyFilters() {
    if (lastReport) renderRules(lastReport);
  }

  // Project-standard modal (cf. lesson_rule_mapping approve modal):
  // .modal-overlay.show, data-*-modal-close buttons, overlay-click + Escape close.
  function openEnsureModal() {
    const modal = $("#wi-ensure-modal-overlay");
    const missing = lastReport?.summary?.rows_missing;
    $("#wi-ensure-modal-text").textContent = missing
      ? `Create ${missing} missing GrammarRuleRows from blueprint expectations? Existing rows will not be overwritten.`
      : "Create missing GrammarRuleRows from blueprint expectations? Existing rows will not be overwritten.";
    modal.classList.add("show");
    modal.setAttribute("aria-hidden", "false");
    modal.querySelector("#wi-confirm-ensure").focus();
  }

  function closeEnsureModal() {
    const modal = $("#wi-ensure-modal-overlay");
    modal.classList.remove("show");
    modal.setAttribute("aria-hidden", "true");
  }

  async function ensureTables() {
    closeEnsureModal();
    const btn = $("#wiEnsureBtn");
    btn.disabled = true;
    setStatus("Creating missing rows…");
    try {
      const data = await api("/api/admin/word-ingestion/tables/ensure", {
        method: "POST",
        body: JSON.stringify({ dry_run: false }),
      });
      renderRules(data);
      setStatus(`Created ${data.summary.rows_created} rows. ` +
        (data.sequence_step_completed ? "Sequence step 1 completed." :
         `${data.summary.blocked_no_blueprint_rows} rules remain blocked (no blueprint rows).`));
      loadSequence();
    } catch (e) { setStatus(e.message); }
    btn.disabled = false;
  }

  async function loadSequence() {
    try {
      const data = await api("/api/admin/word-ingestion/sequence");
      renderSequence(data.steps);
    } catch (e) { $("#wiSequence").innerHTML = `<span class="muted">${esc(e.message)}</span>`; }
  }

  /* ---------------- closed-class inventories ---------------- */
  let currentInventoryId = null;
  let currentCategorySlug = null;
  let currentItems = [];
  // Active light-pipeline run (survives category-tab switches): captured at
  // click time so streamed events never land on the wrong inventory.
  let lightRun = null; // {inventoryId, slug, label, index, total}

  function invMsg(msg) { const el = $("#wiInvMsg"); if (el) el.textContent = msg; }

  function categoryLabel(slug) {
    if (!slug) return "another category";
    const chip = document.querySelector(`#wiInvCats button[data-cat="${slug}"]`);
    if (!chip) return slug;
    return (chip.dataset.label || chip.textContent).replace(/\s*✓$/, "").replace(/\s*⟳.*$/, "").trim();
  }

  function updateLightRunUI() {
    document.querySelectorAll("#wiInvCats button").forEach((chip) => {
      if (!chip.dataset.label) chip.dataset.label = chip.textContent.replace(/\s*✓$/, "").replace(/\s*⟳.*$/, "").trim();
      const running = lightRun && chip.dataset.cat === lightRun.slug;
      chip.classList.toggle("is-running", !!running);
      chip.textContent = chip.dataset.label
        + (chip.dataset.done ? " ✓" : "")
        + (running ? ` ⟳ ${lightRun.index}/${lightRun.total}` : "");
    });
    const box = $("#wiLightProgress");
    if (box) box.hidden = !(lightRun && lightRun.inventoryId === currentInventoryId);
    const banner = $("#wiLightBanner");
    if (banner) {
      if (lightRun && lightRun.inventoryId !== currentInventoryId) {
        banner.hidden = false;
        banner.innerHTML = `⟳ Running <b>${esc(lightRun.label)}</b> light pipeline — ${lightRun.index}/${lightRun.total} imported. `
          + `You are viewing <b>${esc(categoryLabel(currentCategorySlug))}</b>; the run continues in the background.`;
      } else {
        banner.hidden = true;
      }
    }
  }

  function updateInvButtons() {
    if (lightRun) { // one run at a time, whatever tab is being viewed
      $("#wiRunLightBtn").disabled = true;
      $("#wiCollectBtn").disabled = true;
      $("#wiCloseInvBtn").disabled = true;
      return;
    }
    const hasApproved = currentItems.some((i) => i.status === "approved");
    $("#wiCollectBtn").disabled = false;
    $("#wiRunLightBtn").disabled = !currentInventoryId || !hasApproved;
    $("#wiCloseInvBtn").disabled = !currentInventoryId;
  }

  function selectedPair() {
    const sel = $("#wiPairSelect");
    const opt = sel.options[sel.selectedIndex];
    return opt ? JSON.parse(opt.dataset.pair) : null;
  }

  function selectedCategory() {
    return document.querySelector("#wiInvCats button.is-active")?.dataset.cat || "article";
  }

  function renderInvStatus(summary) {
    if (!summary) { $("#wiInvStatus").innerHTML = `<span class="muted small">Pick a pair and category, then collect candidates.</span>`; return; }
    const c = summary.counts || {};
    $("#wiInvStatus").innerHTML = [
      [summary.category_slug, "category"],
      [summary.status, "inventory"],
      [c.candidate || 0, "candidates"],
      [c.approved || 0, "approved"],
      [c.rejected || 0, "rejected"],
      [c.imported || 0, "imported"],
    ].map(([n, label]) => `<div class="stat"><b>${esc(n)}</b><span>${esc(label)}</span></div>`).join("");
  }

  function sourceLabel(sources) {
    return (sources || []).map((s) => {
      if (s.type === "blueprint") return `blueprint · ${s.rule_name} ×${s.count}`;
      if (s.type === "lesson_markdown") return `lessons ×${s.count}`;
      if (s.type === "existing_word") return "in lexicon";
      return s.type;
    }).join("; ") || "—";
  }

  function renderInvItems() {
    const body = $("#wiInvBody");
    if (!currentItems.length) {
      body.innerHTML = `<tr><td colspan="5" class="muted">No candidates. Press “Collect candidates”.</td></tr>`;
      return;
    }
    const pillCls = { candidate: "grey", approved: "info", rejected: "bad", imported: "ok" };
    body.innerHTML = currentItems.map((item) => {
      const imp = item.import_details
        ? (item.import_details.complete_for_class ? `<span class="pill ok">complete-for-class</span>`
           : `<span class="pill warn">missing: ${esc((item.import_details.missing || []).join(", "))}</span>`)
        : "—";
      const actions = item.status === "imported" ? "—" : `
        <button type="button" class="btn secondary" data-inv-status="approved" data-item="${item.id}" ${item.status === "approved" ? "disabled" : ""}>Approve</button>
        <button type="button" class="btn ghost" data-inv-status="rejected" data-item="${item.id}" ${item.status === "rejected" ? "disabled" : ""}>Reject</button>`;
      return `<tr>
        <td><code>${esc(item.word_text)}</code></td>
        <td class="small muted">${esc(sourceLabel(item.sources))}</td>
        <td><span class="pill ${pillCls[item.status] || "grey"}">${esc(item.status)}</span></td>
        <td>${imp}</td>
        <td><div class="actions" style="margin-top:0">${actions}</div></td>
      </tr>`;
    }).join("");
    body.querySelectorAll("[data-inv-status]").forEach((btn) =>
      btn.addEventListener("click", () => setItemStatus(btn.dataset.item, btn.dataset.invStatus)));
  }

  async function setItemStatus(itemId, status) {
    try {
      await api(`/api/admin/word-ingestion/inventories/items/${itemId}/status`, {
        method: "POST", body: JSON.stringify({ status }),
      });
      const item = currentItems.find((i) => i.id === itemId);
      if (item) item.status = status;
      renderInvItems();
      updateInvButtons();
      refreshInvStatusCounts();
    } catch (e) { invMsg(e.message); }
  }

  function markCategoryChips(inventories) {
    const pair = selectedPair();
    if (!pair) return;
    const closedSlugs = new Set(
      inventories
        .filter((i) => i.language_id === pair.target_language_id && i.native_language_id === pair.native_language_id && i.status === "closed")
        .map((i) => i.category_slug)
    );
    document.querySelectorAll("#wiInvCats button").forEach((chip) => {
      if (!chip.dataset.label) chip.dataset.label = chip.textContent.replace(/\s*✓$/, "").replace(/\s*⟳.*$/, "").trim();
      const done = closedSlugs.has(chip.dataset.cat);
      chip.classList.toggle("done", done);
      chip.dataset.done = done ? "1" : "";
    });
    updateLightRunUI(); // chip text (✓ suffix + ⟳ count) composed there
  }

  async function refreshInvStatusCounts() {
    try {
      const data = await api("/api/admin/word-ingestion/inventories");
      markCategoryChips(data.inventories);
      const inv = data.inventories.find((i) => i.id === currentInventoryId);
      if (inv) renderInvStatus({ category_slug: inv.category_slug, status: inv.status, counts: inv.counts });
    } catch (e) { /* counts are cosmetic */ }
  }

  async function loadInventoryForSelection() {
    const pair = selectedPair();
    if (!pair) return;
    try {
      const data = await api("/api/admin/word-ingestion/inventories");
      markCategoryChips(data.inventories);
      const inv = data.inventories.find((i) =>
        i.language_id === pair.target_language_id &&
        i.native_language_id === pair.native_language_id &&
        i.category_slug === selectedCategory());
      if (!inv) {
        currentInventoryId = null;
        currentCategorySlug = selectedCategory();
        currentItems = [];
        renderInvStatus(null);
        renderInvItems();
        updateInvButtons();
        updateLightRunUI();
        return;
      }
      currentInventoryId = inv.id;
      currentCategorySlug = inv.category_slug;
      const itemsData = await api(`/api/admin/word-ingestion/inventories/${inv.id}/items`);
      currentItems = itemsData.items;
      renderInvStatus({ category_slug: inv.category_slug, status: inv.status, counts: inv.counts });
      renderInvItems();
      updateInvButtons();
      updateLightRunUI();
      $("#wiCloseInvBtn").textContent = inv.status === "closed" ? "Reopen inventory" : "Mark closed";
    } catch (e) { invMsg(e.message); }
  }

  async function collectCandidates() {
    if (lightRun) { invMsg(`Light pipeline running for ${lightRun.label} — wait for it to finish.`); return; }
    const pair = selectedPair();
    if (!pair) { invMsg("No language pair available."); return; }
    invMsg("Collecting candidates…");
    try {
      const data = await api("/api/admin/word-ingestion/inventories/collect", {
        method: "POST",
        body: JSON.stringify({
          language_id: pair.target_language_id,
          native_language_id: pair.native_language_id,
          category_slug: selectedCategory(),
        }),
      });
      currentInventoryId = data.inventory_id;
      currentCategorySlug = data.category_slug;
      currentItems = data.items;
      renderInvStatus({ category_slug: data.category_slug, status: data.status, counts: countBy(currentItems) });
      renderInvItems();
      invMsg(`${data.collected_unique} unique candidates (${data.items_created} new). Approve the real members, reject the rest.`);
      updateInvButtons();
      $("#wiCloseInvBtn").textContent = data.status === "closed" ? "Reopen inventory" : "Mark closed";
    } catch (e) { invMsg(e.message); }
  }

  function countBy(items) {
    const counts = {};
    items.forEach((i) => { counts[i.status] = (counts[i.status] || 0) + 1; });
    return counts;
  }

  function openLightModal() {
    if (!currentInventoryId) { invMsg("Collect candidates first."); return; }
    const approved = currentItems.filter((i) => i.status === "approved").length;
    if (!approved) { invMsg("No approved items to import."); return; }
    $("#wi-light-modal-text").textContent =
      `Run the light pipeline for ${approved} approved item(s)? Words, translations, covering-rule assignments and forms will be created; gaps become queued word tasks.`;
    const modal = $("#wi-light-modal-overlay");
    modal.classList.add("show");
    modal.setAttribute("aria-hidden", "false");
    modal.querySelector("#wi-confirm-light").focus();
  }

  function closeLightModal() {
    const modal = $("#wi-light-modal-overlay");
    modal.classList.remove("show");
    modal.setAttribute("aria-hidden", "true");
  }

  function setLightRunning(on) {
    if (on && lightRun) {
      $("#wiLightBar").style.width = "0%";
      $("#wiLightText").textContent = `${lightRun.label}: starting (${lightRun.total} approved)…`;
    }
    updateInvButtons();
    updateLightRunUI();
  }

  function onLightItem(payload) {
    const { index, total, result } = payload;
    if (lightRun) { lightRun.index = index; lightRun.total = total; }
    if (lightRun && lightRun.inventoryId === currentInventoryId) {
      const pct = total ? Math.round((index / total) * 100) : 100;
      $("#wiLightBar").style.width = pct + "%";
      const verdict = result.complete_for_class
        ? "complete ✓"
        : `missing: ${(result.missing || []).join(", ")}`;
      $("#wiLightText").textContent = `${lightRun.label} — ${index} / ${total} — ${result.word_text}: ${verdict}`;
      // Reflect this item immediately (server commits per item) — only on
      // the tab that started the run; other tabs just show the banner.
      const item = currentItems.find((i) => i.id === result.item_id);
      if (item) {
        item.status = "imported";
        item.import_details = result;
        renderInvItems();
      }
    }
    updateLightRunUI();
  }

  async function runLight() {
    closeLightModal();
    if (lightRun) { invMsg(`Light pipeline already running for ${lightRun.label}.`); return; }
    // Capture run context now: the admin may switch category tabs mid-run.
    const runInventoryId = currentInventoryId;
    const runSlug = currentCategorySlug || selectedCategory();
    const runLabel = categoryLabel(runSlug);
    const approvedCount = currentItems.filter((i) => i.status === "approved").length;
    lightRun = { inventoryId: runInventoryId, slug: runSlug, label: runLabel, index: 0, total: approvedCount };
    setLightRunning(true);
    invMsg(`Running light pipeline for ${runLabel} (${approvedCount} approved)…`);
    try {
      const response = await fetch(`/api/admin/word-ingestion/inventories/${runInventoryId}/run-light/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || `Request failed (${response.status})`);
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let failure = null;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let sep;
        while ((sep = buffer.indexOf("\n\n")) >= 0) {
          const block = buffer.slice(0, sep);
          buffer = buffer.slice(sep + 2);
          let event = "message";
          let data = null;
          block.split("\n").forEach((line) => {
            if (line.startsWith("event:")) event = line.slice(6).trim();
            if (line.startsWith("data:")) { try { data = JSON.parse(line.slice(5).trim()); } catch (_) { /* partial line */ } }
          });
          if (!data) continue;
          if (event === "item") onLightItem(data);
          else if (event === "error") failure = new Error(data.detail || "Light pipeline failed");
          else if (event === "done") {
            invMsg(`${runLabel}: imported ${data.processed} — ${data.complete_for_class} complete-for-class, ${data.incomplete} queued with gaps.`);
          }
        }
      }
      if (failure) throw failure;
    } catch (e) {
      invMsg(`${runLabel}: stopped — ${e.message} Imported items are saved; rerun to continue with the rest.`);
    } finally {
      const viewingRun = currentInventoryId === runInventoryId;
      lightRun = null;
      updateInvButtons();
      updateLightRunUI();
      if (viewingRun) {
        await collectRefreshItems();
      } else {
        await refreshInvStatusCounts();
      }
      loadSequence();
    }
  }

  async function collectRefreshItems() {
    const data = await api(`/api/admin/word-ingestion/inventories/${currentInventoryId}/items`);
    currentItems = data.items;
    renderInvItems();
    updateInvButtons();
  }

  async function toggleClosed() {
    if (!currentInventoryId) { invMsg("Collect candidates first."); return; }
    const isClosed = $("#wiCloseInvBtn").textContent.includes("Reopen");
    try {
      const data = await api(`/api/admin/word-ingestion/inventories/${currentInventoryId}/close`, {
        method: "POST", body: JSON.stringify({ closed: !isClosed }),
      });
      $("#wiCloseInvBtn").textContent = data.status === "closed" ? "Reopen inventory" : "Mark closed";
      invMsg(data.status === "closed" ? "Inventory marked closed (exhaustive)." : "Inventory reopened.");
      refreshInvStatusCounts();
      loadSequence();
    } catch (e) { invMsg(e.message); }
  }

  async function loadPairs() {
    try {
      const data = await api("/api/language-pairs");
      const pairs = data.language_pairs || [];
      $("#wiPairSelect").innerHTML = pairs.map((p) =>
        `<option value="${esc(p.pair_id)}" data-pair='${esc(JSON.stringify({ target_language_id: p.target_language_id, native_language_id: p.native_language_id }))}'>${esc(p.target_name)} → ${esc(p.native_name)}</option>`
      ).join("");
      loadInventoryForSelection();
    } catch (e) { invMsg(e.message); }
  }

  /* ---------------- single-word form (UI-2) ---------------- */
  let wordCategories = [];
  let wordMode = "type";
  let wordQueue = [];
  let wordLastDone = null;
  // Per-candidate admin ticks (keyed by run-local candidate key). Defaults:
  // accept band ticked, review/skip unticked (plan §12 Q9: a bad exercise is
  // worse than a skipped one). Kept in JS state so streamed re-renders of
  // the suitability stage don't lose tick changes.
  let suitabilityChoices = {};

  function wordMsg(msg) { const el = $("#wiWordMsg"); if (el) el.textContent = msg; }
  function wordPair() {
    const sel = $("#wiWordPairSelect");
    const opt = sel && sel.options[sel.selectedIndex];
    return opt ? JSON.parse(opt.dataset.pair) : null;
  }
  function pct(p) { return p === null || p === undefined ? "—" : `${Math.round(p * 100)}%`; }
  function bandPill(band) {
    const cls = band === "accept" ? "ok" : band === "review" ? "warn" : "grey";
    return `<span class="pill ${cls}">${esc(band)}</span>`;
  }

  async function loadWordCategories() {
    try {
      const data = await api("/api/admin/word-ingestion/categories");
      wordCategories = data.categories || [];
      const opts = wordCategories.map((c) =>
        `<option value="${esc(c.id)}" data-slug="${esc(c.slug)}">${esc(c.name)} (${esc(c.pipeline_mode)})</option>`).join("");
      $("#wiWordCategory").innerHTML = `<option value="">detect</option>` + opts;
      $("#wiConfirmCategory").innerHTML = opts;
    } catch (e) { wordMsg(e.message); }
  }

  async function loadWordPairs() {
    try {
      const data = await api("/api/language-pairs");
      const pairs = data.language_pairs || [];
      $("#wiWordPairSelect").innerHTML = pairs.map((p) =>
        `<option value="${esc(p.pair_id)}" data-pair='${esc(JSON.stringify({ target_language_id: p.target_language_id, native_language_id: p.native_language_id }))}'>${esc(p.target_name)} → ${esc(p.native_name)}</option>`
      ).join("");
    } catch (e) { wordMsg(e.message); }
  }

  async function loadQueue() {
    const sel = $("#wiQueueSelect");
    try {
      const data = await api("/api/admin/word-ingestion/queue?limit=200");
      wordQueue = data.queue || [];
      sel.innerHTML = wordQueue.length ? wordQueue.map((q) =>
        `<option value="${esc(q.task_id)}" data-base-word="${esc(q.base_word_id || "")}" data-word="${esc(q.word_text)}" data-sense="${esc(q.sense_hint || "")}" data-slug="${esc(q.category_slug || "")}">${esc(q.word_text)} · ${esc(q.category_slug)} · ${esc(q.trigger || "")}/${esc(q.status)} · refs ${q.reference_count}${q.reason ? " — " + esc(q.reason) : ""}</option>`
      ).join("") : `<option value="">(queue empty)</option>`;
    } catch (e) { wordMsg(e.message); }
  }

  function renderLookupStage(d) {
    const state = d.state || {};
    const missing = (state.missing || []).join(", ") || "none";
    let html = `<div class="wi-stage"><h3>1 · Lookup — ${esc(d.outcome)}</h3>`;
    if (d.base_word_text) html += `<p class="small">Existing word: <b>${esc(d.base_word_text)}</b> · missing: ${esc(missing)}${state.accepted_translation_only ? " · <span class='pill ok'>accepted translation-only</span>" : ""}</p>`;
    if (d.lemma_resolution && d.lemma_resolution.lemma) html += `<p class="small">Lemma: <b>${esc(d.lemma_resolution.lemma)}</b> (from “${esc(d.typed_text)}”)</p>`;
    if (d.accent_folded_candidates && d.accent_folded_candidates.length) html += `<p class="small muted">Did you mean: ${d.accent_folded_candidates.map(esc).join(", ")}</p>`;
    if (d.candidates && d.candidates.length > 1) html += `<p class="small">Multiple rows match — pick the right word type in “Confirm &amp; save” below.</p>`;
    return html + `</div>`;
  }

  function renderClassifyStage(c) {
    if (!c) return "";
    const top = (c.candidates || []).slice(0, 5);
    const bars = top.map((x) =>
      `<div class="confbar"><span style="min-width:110px">${esc(x.slug)}</span><span class="track"><i style="width:${Math.round((x.probability || 0) * 100)}%"></i></span><span>${pct(x.probability)}</span></div>`).join("");
    const lang = c.language_check || {};
    return `<div class="wi-stage"><h3>2 · Classification — ${esc(c.status)} <span class="pill ${c.status === "confident" ? "ok" : "warn"}">${esc(c.primary_slug || "—")}</span></h3>
      ${bars}
      <p class="small muted">Language check (target language?): ${pct(lang.probability)} · ${esc(lang.status || "—")}</p></div>`;
  }

  function renderSuitabilityStage(s) {
    if (!s) return "";
    const counts = s.counts || {};
    let html = `<div class="wi-stage"><h3>3 · Suitability report</h3>
      <div class="stat-row">
        <div class="stat"><b>${counts.accept || 0}</b><span>accept</span></div>
        <div class="stat"><b>${counts.review || 0}</b><span>review</span></div>
        <div class="stat"><b>${counts.skip || 0}</b><span>skip</span></div>
        <div class="stat"><b>${s.rules_considered || 0}</b><span>rules</span></div>
      </div>`;
    if (s._partial) {
      html += `<p class="small muted" role="status">⟳ Resolving rules one by one — ${s._partial.resolved}/${s._partial.total} candidates (batch ${s._partial.batch_index}/${s._partial.batch_total}) · latest: <b>${esc(s._partial.rule_name || "")}</b></p>`;
    }
    (s.candidates || []).forEach((cand) => {
      if (!(cand.key in suitabilityChoices)) suitabilityChoices[cand.key] = cand.band === "accept";
    });
    const chosenCount = (s.candidates || []).filter((c) => suitabilityChoices[c.key]).length;
    if ((s.candidates || []).length) {
      html += `<p class="small muted">Tick exercises to include at Confirm — accept pre-ticked; review/skip unticked unless you tick them (recorded as overrides). ${chosenCount}/${s.candidates.length} chosen.</p>`;
    }
    const byLesson = {};
    (s.candidates || []).forEach((cand) => {
      const key = `${cand.lesson_order}. ${cand.lesson}`;
      (byLesson[key] = byLesson[key] || []).push(cand);
    });
    Object.keys(byLesson).sort().forEach((lesson) => {
      html += `<div class="wi-lesson"><h4>${esc(lesson)}</h4><div class="wi-tablewrap"><table class="wi-table"><thead><tr><th><input type="checkbox" data-suit-lesson-all="${esc(lesson)}" title="Tick/untick whole lesson" aria-label="Tick/untick whole lesson"></th><th>Kind</th><th>Rule</th><th>Step</th><th class="num">Fit</th><th>Decision</th></tr></thead><tbody>`;
      byLesson[lesson].forEach((cand) => {
        const checked = suitabilityChoices[cand.key] ? " checked" : "";
        html += `<tr><td><input type="checkbox" class="wi-suit-choice" data-suit-key="${esc(cand.key)}" data-suit-lesson="${esc(lesson)}"${checked} aria-label="Include this exercise at Confirm"></td><td>${esc(cand.kind)}</td><td>${esc(cand.rule_name)}</td><td>${esc(cand.step_number)} · ${esc(cand.step_title || "")}</td><td class="num">${pct(cand.probability)}</td><td>${bandPill(cand.band)}</td></tr>`;
      });
      html += `</tbody></table></div></div>`;
    });
    if (s.blocked_no_step && s.blocked_no_step.length) html += `<p class="small muted">${s.blocked_no_step.length} blueprint(s) blocked — rule has no linked lesson step.</p>`;
    if (s.excluded_unclassified && s.excluded_unclassified.length) html += `<p class="small muted">${s.excluded_unclassified.length} blueprint(s) excluded — word_types not yet classified.</p>`;
    if (s.excluded_pattern && s.excluded_pattern.length) html += `<p class="small muted">${s.excluded_pattern.length} blueprint(s) excluded — pattern mismatch (word subtypes don’t match this blueprint’s requirement).</p>`;
    return html + `</div>`;
  }

  function selectedQueueItem() {
    const sel = $("#wiQueueSelect");
    const opt = sel.options[sel.selectedIndex];
    if (!opt || !opt.value) return null;
    return { task_id: opt.value, base_word_id: opt.dataset.baseWord, word_text: opt.dataset.word, sense_hint: opt.dataset.sense, slug: opt.dataset.slug };
  }

  async function runWord() {
    const pair = wordPair();
    if (!pair) { wordMsg("Pick a language pair first."); return; }
    let payload;
    if (wordMode === "pick") {
      const q = selectedQueueItem();
      if (!q) { wordMsg("Queue is empty — nothing to pick."); return; }
      payload = { text: q.word_text, language_id: pair.target_language_id, native_language_id: pair.native_language_id, sense_hint: q.sense_hint || "" };
    } else {
      const text = $("#wiWordText").value.trim();
      if (!text) { wordMsg("Type a word first."); return; }
      payload = {
        text,
        language_id: pair.target_language_id,
        native_language_id: pair.native_language_id,
        word_category_id: $("#wiWordCategory").value || null,
        sense_hint: $("#wiWordSense").value.trim(),
        context_sentence: $("#wiWordContext").value.trim() || null,
        gloss: $("#wiWordGloss").value.trim() || null,
      };
      const tr = $("#wiWordTranslation").value.trim();
      if (tr) payload.translation_present = true;
    }
    const btn = $("#wiRunWordBtn");
    btn.disabled = true;
    wordLastDone = null;
    suitabilityChoices = {};
    $("#wiWordConfirm").hidden = true;
    $("#wiWordStages").innerHTML = `<div class="wi-stage"><h3>Running… lookup</h3></div>`;
    wordMsg("Running pipeline…");
    try {
      const response = await fetch("/api/admin/word-ingestion/run", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || `Request failed (${response.status})`);
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      const stages = { lookup: "", classification: "", pattern: "", suitability: "" };
      const suitPartialCandidates = [];
      const paintSuitabilityPartial = (b) => {
        suitPartialCandidates.push(...(b.candidates || []));
        const counts = { accept: 0, review: 0, skip: 0 };
        suitPartialCandidates.forEach((c) => { if (counts[c.band] !== undefined) counts[c.band] += 1; });
        stages.suitability = renderSuitabilityStage({
          candidates: suitPartialCandidates,
          counts,
          rules_considered: "",
          _partial: b,
        });
        paint();
      };
      const paint = () => {
        $("#wiWordStages").innerHTML = stages.lookup + stages.classification + stages.pattern + stages.suitability || `<div class="wi-stage"><h3>Running…</h3></div>`;
      };
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let sep;
        while ((sep = buffer.indexOf("\n\n")) >= 0) {
          const block = buffer.slice(0, sep);
          buffer = buffer.slice(sep + 2);
          let event = "message"; let data = null;
          block.split("\n").forEach((line) => {
            if (line.startsWith("event:")) event = line.slice(6).trim();
            if (line.startsWith("data:")) { try { data = JSON.parse(line.slice(5).trim()); } catch (_) {} }
          });
          if (!data) continue;
          if (event === "stage_complete" && data.lookup) { stages.lookup = renderLookupStage(data.lookup); paint(); }
          if (event === "stage_complete" && data.classification) { stages.classification = renderClassifyStage(data.classification); paint(); }
          if (event === "word_pattern" && data.word_pattern) {
            const wp = data.word_pattern;
            stages.pattern = `<div class="wi-stage"><h3>Word pattern <span class="pill info">${esc(wp.pattern || "—")}</span> <span class="pill grey">${esc(wp.source || "")}</span></h3><p class="small">${esc(wp.facts)}</p></div>`;
            paint();
          }
          if (event === "stage_start" && data.stage === "suitability" && !stages.suitability) {
            stages.suitability = `<div class="wi-stage"><h3>3 · Suitability report</h3><p class="small muted" role="status">⟳ Resolving rules one by one…</p></div>`;
            paint();
          }
          if (event === "suitability_batch" && data.batch) { paintSuitabilityPartial(data.batch); }
          if (event === "stage_complete" && data.suitability) { stages.suitability = renderSuitabilityStage(data.suitability); paint(); }
          if (event === "error") throw new Error(data.message || "Pipeline failed");
          if (event === "done") { wordLastDone = data; wordMsg(data.message || "Done."); }
        }
      }
      if (wordLastDone) {
        if (!stages.lookup && wordLastDone.lookup) stages.lookup = renderLookupStage(wordLastDone.lookup);
        if (!stages.classification && wordLastDone.classification) stages.classification = renderClassifyStage(wordLastDone.classification);
        if (!stages.suitability && wordLastDone.suitability) stages.suitability = renderSuitabilityStage(wordLastDone.suitability);
        paint();
        maybeShowConfirm(payload);
      }
    } catch (e) { wordMsg(e.message); }
    btn.disabled = false;
  }

  function confirmLemmaText(done, payload) {
    const lk = done.lookup || {};
    return lk.base_word_text || (lk.lemma_resolution && lk.lemma_resolution.lemma) || payload.text;
  }

  function maybeShowConfirm(payload) {
    const done = wordLastDone;
    const confirmable = ["full", "light", "stub", "ambiguous"];
    if (!confirmable.includes(done.route)) return;
    const slug = done.category_slug
      || (done.classification && done.classification.primary_slug)
      || (wordMode === "pick" && selectedQueueItem() ? selectedQueueItem().slug : "");
    const sel = $("#wiConfirmCategory");
    const hit = [...sel.options].find((o) => o.dataset.slug === slug);
    if (hit) sel.value = hit.value;
    const modeNote = done.mode === "light" ? "Light word: saving also assigns the covering rule + forms (or queues a gap task)."
      : done.mode === "stub" ? "Name (stub-class): saving only creates the word row."
      : done.route === "ambiguous" ? "Ambiguous: pick the correct word type/sense, then save."
      : "Full word: saving creates the word row; paradigm forms + exercises come in Phase 3, so it stays queued as partial.";
    $("#wiConfirmDesc").textContent = `Report for “${confirmLemmaText(done, payload)}”. ${modeNote}`;
    $("#wiConfirmTranslation").value = wordMode === "type" ? $("#wiWordTranslation").value : "";
    $("#wiConfirmMsg").textContent = "";
    $("#wiWordConfirm").hidden = false;
  }

  async function confirmWord() {
    const done = wordLastDone;
    const pair = wordPair();
    const sel = $("#wiConfirmCategory");
    if (!done || !sel.value) { $("#wiConfirmMsg").textContent = "No word type selected."; return; }
    const q = wordMode === "pick" ? selectedQueueItem() : null;
    const payloadBase = wordMode === "pick"
      ? { text: q.word_text, sense_hint: q.sense_hint || "" }
      : { text: $("#wiWordText").value.trim() };
    const body = {
      lemma_text: confirmLemmaText(done, payloadBase),
      language_id: pair.target_language_id,
      native_language_id: pair.native_language_id,
      word_category_id: sel.value,
      sense_hint: (done.lookup && done.lookup.sense_hint) || payloadBase.sense_hint || "",
      translation: $("#wiConfirmTranslation").value.trim() || null,
      task_id: q ? q.task_id : null,
      word_pattern: done.word_pattern || null,
    };
    const suitCandidates = (done.suitability && done.suitability.candidates) || [];
    if (suitCandidates.length) {
      body.suitability_choices = suitCandidates.map((c) => ({
        key: c.key,
        grammar_rule_id: c.grammar_rule_id,
        blueprint_index: c.blueprint_index,
        step_id: c.step_id,
        kind: c.kind,
        band: c.band,
        probability: c.probability,
        accepted: suitabilityChoices[c.key] ?? c.band === "accept",
      }));
    }
    const btn = $("#wiConfirmBtn");
    btn.disabled = true;
    $("#wiConfirmMsg").textContent = "Saving…";
    try {
      const data = await api("/api/admin/word-ingestion/confirm", { method: "POST", body: JSON.stringify(body) });
      const bits = [`Saved “${data.word_text}” (${data.category_slug}, ${data.mode}).`];
      if (data.translation) bits.push(`Translation: ${data.translation}.`);
      if (data.grammar_rule_name) bits.push(`Covering rule: ${data.grammar_rule_name}.`);
      if (data.suitability_review) bits.push(`Chosen exercises: ${data.suitability_review.chosen_count}/${data.suitability_review.candidate_count} (${data.suitability_review.override_count} override(s) vs decider bands).`);
      if (data.missing && data.missing.length) bits.push(`Still missing: ${data.missing.join(", ")} (task ${data.task_status}).`);
      else bits.push("Complete for its class ✓.");
      $("#wiConfirmMsg").textContent = bits.join(" ");
      $("#wiWordConfirm").hidden = true;
      loadPhase3Words(); // newly confirmed word becomes step-4 eligible
      loadPhase5Words();
      if (wordMode === "pick") loadQueue();
    } catch (e) { $("#wiConfirmMsg").textContent = e.message; }
    btn.disabled = false;
  }

  /* ---------------- Phase 3 step 4: generate paradigms ---------------- */
  let phase3WordId = null;

  function applyPhase3Stage() {
    const ensureBtn = document.getElementById("wiEnsureParadigmsBtn");
    if (ensureBtn) ensureBtn.disabled = !phase3WordId;
  }

  let phase3Words = [];

  async function loadPhase3Words() {
    const sel = $("#wiPhase3WordSelect");
    if (!sel) return;
    const previous = sel.value;
    try {
      const data = await api("/api/admin/word-ingestion/phase3/words");
      phase3Words = data.words || [];
      sel.innerHTML = phase3Words.length ? phase3Words.map((w) =>
        `<option value="${esc(w.base_word_id)}" data-word="${esc(w.word_text)}">${esc(w.word_text)} · ${esc(w.category_slug || "")} · ${w.chosen_count} chosen · ${esc(w.task_status)}</option>`
      ).join("") : `<option value="">(no word has passed step 3 yet)</option>`;
      if (previous && phase3Words.some((w) => w.base_word_id === previous)) sel.value = previous;
      syncPhase3FromPicker(true); // reloads (e.g. after an action) keep the click-stage
    } catch (e) { setPhase3Word(null); }
  }

  function syncPhase3FromPicker(preserveStage = false) {
    const sel = $("#wiPhase3WordSelect");
    if (!sel || !sel.value) { setPhase3Word(null); return; }
    const wordObj = phase3Words.find((w) => w.base_word_id === sel.value) || null;
    const opt = sel.options[sel.selectedIndex];
    setPhase3Word(sel.value, wordObj ? wordObj.word_text : (opt ? opt.dataset.word : ""), wordObj, preserveStage);
  }

  function renderPhase3State(wordObj) {
    const stateEl = $("#wiPhase3State");
    const rulesBox = $("#wiPhase3Rules");
    const rulesBody = $("#wiPhase3RulesBody");
    const blockedEl = $("#wiPhase3Blocked");
    if (!stateEl) return;
    if (!wordObj) { stateEl.textContent = ""; if (rulesBox) rulesBox.hidden = true; return; }
    const parts = [];
    const ensure = wordObj.paradigm_ensure;
    if (ensure && ensure.totals) {
      const t = ensure.totals;
      parts.push(`Paradigms (last run): ${t.complete || 0} complete · ${t.incomplete || 0} incomplete · ${t.blocked_no_rows || 0} blocked · ${t.blocked_multiword || 0} parts-based${t.errors ? ` · ${t.errors} errors` : ""} · ${t.forms_created || 0} forms created`);
    } else if (wordObj.assignments_count) {
      parts.push(`Paradigms: ${wordObj.assignments_count} rule assignment(s), ${wordObj.forms_count} forms already generated`);
    } else {
      parts.push("Paradigms: nothing generated yet");
    }
    if (wordObj.paradigms_generated) {
      parts.push("Paradigms generated ✓ — this word is ready for step 5 (Exercises)");
    }
    stateEl.textContent = parts.join("  |  ");
    if (rulesBox && rulesBody) {
      const reports = (ensure && ensure.rules) || [];
      const formsByRule = new Map(
        (wordObj.generated_forms || []).map((g) => [g.grammar_rule_id, g.forms || []])
      );
      const statusPill = (s) =>
        `<span class="pill ${s === "complete" ? "ok" : s === "incomplete" ? "warn" : s === "error" ? "bad" : "grey"}">${esc(s === "blocked_multiword" ? "parts-based" : s)}</span>`;
      const reportByRule = new Map(reports.map((r) => [r.grammar_rule_id, r]));
      // Row labels are GrammarRuleRow labels. For verb paradigms they are
      // persons (Yo/Tú/…) — meaningful "label: form" pairs. But many noun
      // rules' blueprint rows are EXAMPLE words (libro/papel/luz…,
      // agua/libros/tiempo; participle rows hablar/comer/…), so pairing
      // them with this word's form ("libro: mesas") is meaningless. When
      // no label is a known paradigm label, show just the unique forms.
      const paradigmLabels = new Set([
        "yo", "tú", "tu", "él", "ella", "él/ella", "él/ella/usted",
        "nosotros", "nosotras", "vosotros", "vosotras", "ellos", "ellas",
        "ellos/ellas", "ellos/ellas/ustedes", "usted", "ustedes", "vos",
        "i", "you", "he", "she", "he/she", "it", "we", "you all", "they",
        "masculino", "femenino", "singular", "plural",
      ]);
      const normLabel = (l) =>
        (l || "").trim().toLowerCase().replace(/,\s*no$/, "");
      const formsHtml = (forms) => {
        if (forms.every((f) => !paradigmLabels.has(normLabel(f.label)))) {
          const unique = [...new Set(forms.map((f) => f.form))];
          return `${unique.map((f) => `<b>${esc(f)}</b>`).join(" · ")} <span class="muted">(blueprint example rows — label omitted)</span>`;
        }
        return forms.map((f) => `${esc(f.label)}: <b>${esc(f.form)}</b>`).join(" · ");
      };
      // Union of last-run rules and rules that actually have generated forms.
      const ruleIds = [...new Set([...reports.map((r) => r.grammar_rule_id), ...formsByRule.keys()])];
      // Parts-based rules with no ensured prerequisites and no assembled
      // forms cannot be shown meaningfully (e.g. reflexive pronoun parts):
      // list them as blocked below instead of empty 0/N rows.
      const hasPrereq = (r) => {
        const p = (r && r.prerequisites) || {};
        return (p.auxiliary || []).length > 0 || !!p.own_token || !!p.command_form || !!p.decomposition;
      };
      const isBlockedMulti = (x) =>
        x.report && x.report.status === "blocked_multiword"
        && !hasPrereq(x.report) && !x.forms.length;
      const visible = ruleIds
        .map((rid) => ({ rid, report: reportByRule.get(rid) || null, forms: formsByRule.get(rid) || [] }))
        .filter((x) => !isBlockedMulti(x) && ((x.report && x.report.status !== "blocked_no_rows") || x.forms.length));
      const blocked = reports.filter((r) => r.status === "blocked_no_rows");
      const blockedMulti = reports.filter((r) =>
        r.status === "blocked_multiword" && !hasPrereq(r)
        && !(formsByRule.get(r.grammar_rule_id) || []).length);
      rulesBox.hidden = !visible.length && !blocked.length && !blockedMulti.length;
      rulesBody.innerHTML = visible.map((x) => {
        const name = (x.report && x.report.rule_name) || (wordObj.generated_forms || []).find((g) => g.grammar_rule_id === x.rid)?.rule_name || x.rid;
        let formsText;
        let rowsText;
        if (x.report && x.report.status === "blocked_multiword") {
          // Compound rule stores no forms itself: rows ready = rows whose
          // parts (auxiliary + own token) are both ensured, from the stored
          // prerequisite counts of the last run.
          const pre = x.report.prerequisites || {};
          const auxTotal = (pre.auxiliary || []).reduce(
            (s, a) => s + ((a.forms_existing || 0) + (a.forms_created || 0)), 0);
          const ownTotal = pre.own_token
            ? (pre.own_token.forms_existing || 0) + (pre.own_token.forms_created || 0) : 0;
          const total = x.report.rows_total || 0;
          // No prerequisites at all means nothing was ensured — don't
          // present the fallback as fully ready (the old 6/6-over-empty bug).
          const ready = !total || !(auxTotal || ownTotal)
            ? 0
            : Math.min(auxTotal || total, ownTotal || total, total);
          const auxNames = (pre.auxiliary || []).map((a) => a.word).join(", ");
          const own = pre.own_token ? `${pre.own_token.role} (${pre.own_token.rule_name || ""})` : "";
          if (x.forms.length) {
            // Assembled display-only from the stored single-token parts
            // (auxiliary forms + own token); DB keeps the parts separate.
            formsText = formsHtml(x.forms);
            rowsText = `${x.forms.length}/${total || x.forms.length}`;
          } else {
            formsText = `<span class="muted">assembled from parts at exercise time${auxNames || own ? ` — ${esc([auxNames, own].filter(Boolean).join(" + "))}` : ""}</span>`;
            rowsText = `${ready}/${total}`;
          }
        } else if (x.forms.length) {
          formsText = formsHtml(x.forms);
          rowsText = x.report && x.report.rows_total
            ? `${(x.report.forms_existing || 0) + (x.report.forms_created || 0)}/${x.report.rows_total}`
            : `${x.forms.length}`;
        } else {
          formsText = `<span class="muted">—</span>`;
          rowsText = x.report && x.report.rows_total
            ? `${(x.report.forms_existing || 0) + (x.report.forms_created || 0)}/${x.report.rows_total}`
            : "0";
        }
        return `<tr><td>${esc(name)}</td><td>${x.report ? statusPill(x.report.status) : `<span class="pill grey">generated</span>`}</td><td class="small">${formsText}</td><td class="num">${rowsText}</td></tr>`;
      }).join("");
      if (blockedEl) {
        const chunks = [];
        if (blocked.length) chunks.push(`Blocked (no paradigm rows): ${blocked.map((r) => r.rule_name || r.grammar_rule_id).join(", ")}`);
        if (blockedMulti.length) chunks.push(`Blocked (parts-based, not assemblable yet — no prerequisites ensured; re-run Generate paradigms): ${blockedMulti.map((r) => r.rule_name || r.grammar_rule_id).join(", ")}`);
        blockedEl.textContent = chunks.join("  |  ");
      }
    }
  }

  function setPhase3Word(id, label, wordObj = null, preserveStage = false) {
    phase3WordId = id || null;
    const box = $("#wiPhase3");
    if (!box) return;
    box.hidden = !phase3WordId;
    if (phase3WordId) {
      $("#wiPhase3Desc").textContent =
        `For “${label}”: generate paradigm forms for its chosen rules. Exercises come next in step 5, once paradigms are generated.`;
      if (!preserveStage) $("#wiPhase3Msg").textContent = "";
      renderPhase3State(wordObj);
    } else {
      renderPhase3State(null);
    }
    applyPhase3Stage();
  }

  async function ensureParadigmsStreamed(msg) {
    // Streamed per rule: generation is minutes-long (one generative call per
    // rule with missing forms), so report progress instead of a frozen spinner.
    const response = await fetch(`/api/admin/word-ingestion/words/${phase3WordId}/ensure-paradigms/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Request failed (${response.status})`);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let full = null;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let sep;
      while ((sep = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, sep);
        buffer = buffer.slice(sep + 2);
        let event = "message"; let data = null;
        block.split("\n").forEach((line) => {
          if (line.startsWith("event:")) event = line.slice(6).trim();
          if (line.startsWith("data:")) { try { data = JSON.parse(line.slice(5).trim()); } catch (_) {} }
        });
        if (!data) continue;
        if (event === "rule") {
          msg.textContent = `Generating paradigms… ${data.rule_index}/${data.rule_total}: ${data.rule_name || data.grammar_rule_id} — ${data.status}${data.forms_created ? ` (+${data.forms_created} forms)` : ""}`;
        } else if (event === "error") {
          throw new Error(data.detail || data.message || "Generation failed");
        } else if (event === "done") {
          full = data;
        }
      }
    }
    if (!full) throw new Error("Generation stream ended without a result");
    return full;
  }

  async function phase3Action() {
    if (!phase3WordId) return;
    const btn = document.getElementById("wiEnsureParadigmsBtn");
    if (btn) btn.disabled = true;
    const msg = $("#wiPhase3Msg");
    msg.textContent = "Generating paradigms… one generative call per rule with missing forms — this can take a minute.";
    try {
      const data = await ensureParadigmsStreamed(msg);
      const t = data.totals || {};
      msg.textContent = `Paradigms generated: ${t.rules || 0} rules — ${t.complete || 0} complete, ${t.incomplete || 0} incomplete, ${t.blocked_no_rows || 0} blocked (no paradigm rows), ${t.blocked_multiword || 0} parts-based (auxiliary + participle ensured), ${t.errors || 0} errors; ${t.forms_created || 0} forms created.`;
    } catch (e) { msg.textContent = e.message; }
    applyPhase3Stage();
    loadPhase3Words(); // refresh already-generated forms (selection preserved)
    loadPhase5Words(); // word may now be exercise-eligible in step 5
  }

  /* ---------------- Phase 3 step 5: generate / preview / approve exercises ---------------- */
  let phase5WordId = null;
  let phase5Words = [];
  let phase5Exercises = [];
  // Whole-draft detail expanded inline under its exercise row, keyed by
  // exercise_id: "loading" | {_error} | detail payload. Absent = collapsed.
  let phase5OpenDetails = {};

  function applyPhase5Stage() {
    const writeBtn = document.getElementById("wiWriteTablesBtn");
    const approveBtn = document.getElementById("wiApproveDraftsBtn");
    const hasDrafts = phase5Exercises.some((e) => e.status === "draft");
    if (writeBtn) writeBtn.disabled = !phase5WordId;
    if (approveBtn) approveBtn.disabled = !phase5WordId || !hasDrafts;
  }

  function renderPhase5State(wordObj) {
    const stateEl = $("#wiPhase5State");
    if (!stateEl) return;
    if (!wordObj) { stateEl.textContent = ""; return; }
    stateEl.textContent = wordObj.drafts_count || wordObj.approved_count
      ? `Exercises: ${wordObj.drafts_count} drafts · ${wordObj.approved_count} approved`
      : "Exercises: none yet — press Generate exercises.";
  }

  function setPhase5Word(id, label, wordObj = null, preserve = false) {
    phase5WordId = id || null;
    const box = $("#wiPhase5");
    if (!box) return;
    box.hidden = !phase5WordId;
    if (phase5WordId) {
      $("#wiPhase5Desc").textContent =
        `For “${label}”: paradigms are generated. Generate draft exercises, preview the whole draft below, then approve.`;
      if (!preserve) {
        $("#wiPhase5Msg").textContent = "";
        phase5OpenDetails = {};
      }
      renderPhase5State(wordObj);
    } else {
      renderPhase5State(null);
    }
    applyPhase5Stage();
  }

  async function loadPhase5Words() {
    const sel = $("#wiPhase5WordSelect");
    if (!sel) return;
    const previous = sel.value;
    try {
      const data = await api("/api/admin/word-ingestion/phase3/words");
      // Picker restricted to words whose paradigms are already generated;
      // the API enforces the same gate per word on generate/approve.
      phase5Words = (data.words || []).filter((w) => w.paradigms_generated || w.exercise_eligible);
      sel.innerHTML = phase5Words.length ? phase5Words.map((w) =>
        `<option value="${esc(w.base_word_id)}" data-word="${esc(w.word_text)}">${esc(w.word_text)} · ${esc(w.category_slug || "")} · ${w.drafts_count || 0} drafts · ${w.approved_count || 0} approved</option>`
      ).join("") : `<option value="">(no word has generated paradigms yet — run step 4 first)</option>`;
      if (previous && phase5Words.some((w) => w.base_word_id === previous)) sel.value = previous;
      syncPhase5FromPicker(true);
    } catch (e) { setPhase5Word(null); }
  }

  function syncPhase5FromPicker(preserve = false) {
    const sel = $("#wiPhase5WordSelect");
    if (!sel || !sel.value) { setPhase5Word(null); return; }
    if (!preserve) { phase5Exercises = []; phase5OpenDetails = {}; }
    const wordObj = phase5Words.find((w) => w.base_word_id === sel.value) || null;
    const opt = sel.options[sel.selectedIndex];
    setPhase5Word(sel.value, wordObj ? wordObj.word_text : (opt ? opt.dataset.word : ""), wordObj, preserve);
    if (phase5WordId) loadPhase5Exercises();
  }

  function renderPhase5Exercises() {
    const box = $("#wiPhase5ExercisesBox");
    const body = $("#wiPhase5ExercisesBody");
    if (!box || !body) return;
    box.hidden = !phase5WordId;
    if (!phase5WordId) { body.innerHTML = ""; return; }
    if (!phase5Exercises.length) {
      body.innerHTML = `<tr><td colspan="6" class="muted">No exercises yet — press “Generate exercises”.</td></tr>`;
    } else {
      const pillCls = { draft: "info", approved: "ok" };
      body.innerHTML = phase5Exercises.map((e) => {
        const open = phase5OpenDetails[e.exercise_id];
        const main = `<tr>
        <td>${esc(e.rule_name || e.grammar_rule_id)}</td>
        <td>${esc(e.kind)}${e.mixed_label ? `<br><span class="pill warn">${esc(e.mixed_label)}</span>` : ""}</td>
        <td><span class="pill ${pillCls[e.status] || "grey"}">${esc(e.status)}</span></td>
        <td class="small">${esc(e.title)}</td>
        <td class="num">${e.cell_count}</td>
        <td><button type="button" class="btn secondary" data-phase5-view="${esc(e.exercise_id)}">${open ? "Hide draft" : "View draft"}</button></td>
      </tr>`;
        // Whole draft expands directly below the exercise row it belongs to.
        const detailRow = open !== undefined
          ? `<tr><td colspan="6">${phase5ExerciseDetailHtml(open)}</td></tr>`
          : "";
        return main + detailRow;
      }).join("");
      body.querySelectorAll("[data-phase5-view]").forEach((btn) =>
        btn.addEventListener("click", () => loadPhase5ExerciseDetail(btn.dataset.phase5View)));
    }
    applyPhase5Stage();
  }

  async function loadPhase5Exercises() {
    if (!phase5WordId) return;
    phase5OpenDetails = {}; // list reload (word switch / generate / approve): collapse all
    try {
      const data = await api(`/api/admin/word-ingestion/words/${phase5WordId}/exercises`);
      phase5Exercises = data.exercises || [];
    } catch (e) {
      phase5Exercises = [];
      const msg = $("#wiPhase5Msg"); if (msg) msg.textContent = e.message;
    }
    renderPhase5Exercises();
  }

  function phase5ExerciseDetailHtml(state) {
    if (state === "loading") {
      return `<div class="wi-exercise-detail muted small" role="status">Loading draft…</div>`;
    }
    if (state && state._error) {
      return `<div class="wi-exercise-detail small" role="alert">${esc(state._error)}</div>`;
    }
    const detail = state;
    const columns = detail.columns || [];
    const header = columns.map((c) => `<th>${esc(c.base_word_text || c.label || "")}</th>`).join("");
    const rowsHtml = (detail.rows || []).map((row) => {
      const cells = columns.map((col) => {
        const cell = (row.cells || []).find((c) => c.column_axis_id === col.column_axis_id);
        if (!cell || cell.value === null || cell.value === undefined) return `<td class="muted">—</td>`;
        const parts = (cell.parts || []).map((p) =>
          `<div>#${p.part_index} ${esc(p.role)}${p.mode ? ` (${esc(p.mode)})` : ""}: <b>${esc(p.value)}</b>${p.base_word_text ? ` <span class="muted">(${esc(p.base_word_text)})</span>` : ""}</div>`
        ).join("");
        const sentence = cell.sentence ? `<div class="wi-exercise-cell-parts">${esc(cell.sentence)}</div>` : "";
        return `<td><b>${esc(cell.value)}</b>${sentence}${parts ? `<div class="wi-exercise-cell-parts">${parts}</div>` : ""}</td>`;
      }).join("");
      return `<tr><td><strong>${esc(row.label || "")}</strong></td>${cells}</tr>`;
    }).join("");
    const itemsHtml = (detail.items || []).map((item) => {
      const prompt = item.sentence || item.prompt_text || "";
      const answer = item.answer_text ? `<div>Answer: <b>${esc(item.answer_text)}</b></div>` : "";
      const options = (item.options || []).map((o) =>
        `<div>${esc(o.key)}. ${esc(o.text)}${o.is_correct ? ` <span class="pill ok">correct</span>` : ""}</div>`
      ).join("");
      return `<div class="wi-exercise-detail"><div class="small muted">${esc(item.prompt_kind)} → ${esc(item.response_kind)}${item.target_text ? ` · target: <b>${esc(item.target_text)}</b>` : ""}</div><b>${esc(prompt)}</b>${answer}${options}</div>`;
    }).join("");
    const pairsHtml = (detail.pairs || []).length
      ? `<div class="wi-tablewrap"><table class="wi-table"><thead><tr><th>Word</th><th>Translation</th></tr></thead><tbody>${detail.pairs.map((p) => `<tr><td><b>${esc(p.word_snapshot)}</b></td><td>${esc(p.translation_snapshot)}</td></tr>`).join("")}</tbody></table></div>`
      : "";
    const gridHtml = (detail.rows || []).length
      ? `<div class="wi-tablewrap"><table class="wi-table"><thead><tr><th>Row</th>${header}</tr></thead><tbody>${rowsHtml}</tbody></table></div>`
      : "";
    return `<div class="wi-exercise-detail">
      <h4 style="margin:0 0 4px">${esc(detail.rule_name || "")} — ${esc(detail.kind)} <span class="pill ${detail.status === "approved" ? "ok" : "info"}">${esc(detail.status)}</span>${detail.mixed_label ? ` <span class="pill warn">${esc(detail.mixed_label)}</span>` : ""}</h4>
      <p class="small muted" style="margin:0 0 6px">${esc(detail.title)}</p>
      ${gridHtml}${itemsHtml}${pairsHtml}
    </div>`;
  }

  async function loadPhase5ExerciseDetail(exerciseId) {
    // Toggle inline: already open/loading/error under this row -> collapse it.
    if (phase5OpenDetails[exerciseId] !== undefined) {
      delete phase5OpenDetails[exerciseId];
      renderPhase5Exercises();
      return;
    }
    const wordId = phase5WordId;
    phase5OpenDetails[exerciseId] = "loading";
    renderPhase5Exercises();
    try {
      const detail = await api(`/api/admin/word-ingestion/words/${wordId}/exercises/${exerciseId}`);
      if (phase5WordId !== wordId) return; // word switched mid-fetch
      phase5OpenDetails[exerciseId] = detail;
    } catch (e) {
      if (phase5WordId !== wordId) return;
      phase5OpenDetails[exerciseId] = { _error: e.message };
    }
    renderPhase5Exercises();
  }

  async function phase5Action(kind) {
    if (!phase5WordId) return;
    const buttons = ["wiWriteTablesBtn", "wiApproveDraftsBtn"]
      .map((id) => document.getElementById(id)).filter(Boolean);
    buttons.forEach((b) => { b.disabled = true; });
    const msg = $("#wiPhase5Msg");
    msg.textContent = kind === "write" ? "Generating exercises…" : "Approving drafts…";
    const paths = {
      write: `/api/admin/word-ingestion/words/${phase5WordId}/write-table-exercises`,
      approve: `/api/admin/word-ingestion/words/${phase5WordId}/approve-drafts`,
    };
    try {
      const data = await api(paths[kind], { method: "POST", body: JSON.stringify({}) });
      if (kind === "write") {
        const errs = (data.errors || []).map((e) => e.error).slice(0, 3).join(" · ");
        msg.textContent = `Drafts: ${(data.created || []).length} created, ${(data.reused || []).length} already existed, ${(data.errors || []).length} skipped${errs ? ` (${errs})` : ""}. Preview them below — press “View draft” for the whole draft.`;
      } else {
        msg.textContent = `Approved ${(data.approved || []).length} draft(s).`;
      }
    } catch (e) { msg.textContent = e.message; }
    applyPhase5Stage();
    loadPhase5Words(); // refresh counts + reload the preview list, selection preserved
  }

  function init() {
    const root = document.querySelector(".word-ingestion");
    if (!root || root.dataset.initialized) return;
    root.dataset.initialized = "1";
    // Click-to-show tooltips (native title only shows on slow hover).
    document.addEventListener("click", (e) => {
      const tip = e.target.closest("[data-tip]");
      document.querySelectorAll("[data-tip].show").forEach((el) => {
        if (el !== tip) el.classList.remove("show");
      });
      if (tip) tip.classList.toggle("show");
    });
    $("#wiEnsureBtn").addEventListener("click", openEnsureModal);
    $("#wiProfileLanguage").addEventListener("change", loadLanguageProfile);
    $("#wiProfileLoad").addEventListener("click", loadLanguageProfile);
    $("#wiProfileSave").addEventListener("click", saveLanguageProfile);
    const ensureModal = $("#wi-ensure-modal-overlay");
    ensureModal.querySelectorAll("[data-wi-modal-close]").forEach((button) =>
      button.addEventListener("click", closeEnsureModal));
    ensureModal.addEventListener("click", (event) => {
      if (event.target === ensureModal) closeEnsureModal();
    });
    ensureModal.querySelector("#wi-confirm-ensure").addEventListener("click", ensureTables);
    ensureModal.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && ensureModal.classList.contains("show")) closeEnsureModal();
    });
    document.querySelectorAll("#wiFilterChips button").forEach((chip) =>
      chip.addEventListener("click", () => {
        document.querySelectorAll("#wiFilterChips button").forEach((c) => c.classList.remove("is-active"));
        chip.classList.add("is-active");
        applyFilters();
      }));
    $("#wiSearch").addEventListener("input", applyFilters);
    document.querySelectorAll("#wiInvCats button").forEach((chip) =>
      chip.addEventListener("click", () => {
        document.querySelectorAll("#wiInvCats button").forEach((c) => c.classList.remove("is-active"));
        chip.classList.add("is-active");
        loadInventoryForSelection();
      }));
    $("#wiPairSelect").addEventListener("change", loadInventoryForSelection);
    $("#wiCollectBtn").addEventListener("click", collectCandidates);
    $("#wiRunLightBtn").addEventListener("click", openLightModal);
    $("#wiCloseInvBtn").addEventListener("click", toggleClosed);
    const lightModal = $("#wi-light-modal-overlay");
    lightModal.querySelectorAll("[data-wi-light-close]").forEach((button) =>
      button.addEventListener("click", closeLightModal));
    lightModal.addEventListener("click", (event) => {
      if (event.target === lightModal) closeLightModal();
    });
    lightModal.querySelector("#wi-confirm-light").addEventListener("click", runLight);
    lightModal.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && lightModal.classList.contains("show")) closeLightModal();
    });
    document.querySelectorAll("#wiWordModeChips button").forEach((chip) =>
      chip.addEventListener("click", () => {
        document.querySelectorAll("#wiWordModeChips button").forEach((c) => c.classList.remove("is-active"));
        chip.classList.add("is-active");
        wordMode = chip.dataset.mode;
        $("#wiTypedBlock").hidden = wordMode !== "type";
        $("#wiPickBlock").hidden = wordMode !== "pick";
        if (wordMode === "pick") loadQueue();
      }));
    document.addEventListener("change", (e) => {
      const box = e.target.closest && e.target.closest(".wi-suit-choice");
      if (box) {
        suitabilityChoices[box.dataset.suitKey] = box.checked;
        return;
      }
      const all = e.target.closest && e.target.closest("[data-suit-lesson-all]");
      if (all) {
        document.querySelectorAll(".wi-suit-choice").forEach((b) => {
          if (b.dataset.suitLesson === all.dataset.suitLessonAll) {
            b.checked = all.checked;
            suitabilityChoices[b.dataset.suitKey] = all.checked;
          }
        });
      }
    });
    $("#wiRunWordBtn").addEventListener("click", runWord);
    $("#wiConfirmBtn").addEventListener("click", confirmWord);
    $("#wiPhase3WordSelect").addEventListener("change", () => syncPhase3FromPicker(false));
    $("#wiPhase3Refresh").addEventListener("click", loadPhase3Words);
    $("#wiEnsureParadigmsBtn").addEventListener("click", () => phase3Action());
    $("#wiPhase5WordSelect").addEventListener("change", () => syncPhase5FromPicker(false));
    $("#wiPhase5Refresh").addEventListener("click", loadPhase5Words);
    $("#wiWriteTablesBtn").addEventListener("click", () => phase5Action("write"));
    $("#wiApproveDraftsBtn").addEventListener("click", () => phase5Action("approve"));
    $("#wiQueueRefresh").addEventListener("click", loadQueue);
    loadSequence();
    loadTables();
    loadProfileLanguages();
    loadPairs();
    loadWordCategories();
    loadWordPairs();
    loadPhase3Words();
    loadPhase5Words();
  }

  document.addEventListener("DOMContentLoaded", init);
  document.addEventListener("htmx:afterSwap", init);
})();
