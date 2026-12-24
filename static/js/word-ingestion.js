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

  const STEP_META = {
    table_creation: ["Create paradigm tables from templates", "Ensure GrammarRuleRows exist for every templated rule."],
    closed_class_inventories: ["Closed-class inventories", "Scrape → approve → light pipeline per closed category."],
    open_class_words: ["Individual open-class words", "Single-word pipeline (UI-2), after inventories."],
  };

  function renderSequence(steps) {
    $("#wiSequence").innerHTML = steps.map((s, i) => {
      const [title, desc] = STEP_META[s.step_key] || [s.step_key, ""];
      const pill = s.done
        ? `<span class="pill ${s.status === "overridden" ? "warn" : "ok"}">${esc(s.status)}${s.completed_by ? " · " + esc(s.completed_by) : ""}</span>`
        : s.can_proceed ? `<span class="pill info">ready to proceed ✓</span>`
        : s.unlocked ? `<span class="pill grey" ${s.blocking_reason ? `data-tip="${esc(s.blocking_reason)}"` : ""}>blocked</span>` : `<span class="pill grey">${i === 0 ? "run first" : "waiting for step " + i}</span>`;
      const canProceed = s.can_proceed !== undefined ? s.can_proceed : s.unlocked;
      return `<div class="flow-step${s.done ? " done" : ""}${s.unlocked || s.done ? "" : " locked"}">
        <span class="n">${i + 1}</span>
        <div class="flow-main"><strong>${esc(title)}</strong>
          <span class="d">${esc(desc)}${s.completed_at ? " · " + esc(s.completed_at) : ""}</span>
        </div>
        ${pill}
        <div class="btns">
          <button type="button" class="btn secondary" data-seq="complete" data-step="${esc(s.step_key)}" title="${esc(s.blocking_reason || "All expected rules are populated — proceed to the next step")}" ${s.done || !canProceed ? "disabled" : ""}>Proceed</button>
          <button type="button" class="btn ghost" data-seq="reset" data-step="${esc(s.step_key)}" title="Return to pending; later steps re-lock" ${s.done ? "" : "disabled"}>Reset</button>
        </div>
      </div>`;
    }).join("");
    document.querySelectorAll("[data-seq]").forEach((btn) =>
      btn.addEventListener("click", () => sequenceAction(btn.dataset.seq, btn.dataset.step)));
  }

  async function sequenceAction(action, stepKey) {
    const path = action === "reset"
      ? "/api/admin/word-ingestion/sequence/reset"
      : "/api/admin/word-ingestion/sequence/complete";
    // "complete" is the derived-gate proceed (server enforces the gate).
    try {
      const data = await api(path, {
        method: "POST",
        body: JSON.stringify({ step_key: stepKey, overridden: action === "override" }),
      });
      renderSequence(data.steps);
      setStatus(`Sequence step ${stepKey}: ${action}.`);
      loadTables();
    } catch (e) { setStatus(e.message); }
  }

  function setStatus(msg) { const el = $("#wiStatus"); if (el) el.textContent = msg; }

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
    loadSequence();
    loadTables();
  }

  document.addEventListener("DOMContentLoaded", init);
  document.addEventListener("htmx:afterSwap", init);
})();
