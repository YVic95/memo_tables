(function () {
    const root = document.querySelector(".focused-explorer");
    if (!root || root.dataset.initialized) return;
    root.dataset.initialized = "true";

    const $ = (selector) => root.querySelector(selector);
    const state = {
        mode: "words",
        query: "",
        wordType: "all",
        exerciseSource: "all",
        offset: 0,
        limit: 50,
        total: 0,
        items: [],
        counts: {},
        selected: null,
        requestVersion: 0,
    };

    const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[char]);

    async function getJson(url) {
        const response = await fetch(url, { headers: { Accept: "application/json" } });
        const body = await response.json();
        if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
        return body;
    }

    function countLabel(value, singular, plural = `${singular}s`) {
        return `${value} ${value === 1 ? singular : plural}`;
    }

    function itemType(item) {
        if (item.type) return item.type;
        return item.source === "guidance" ? "guidance" : "exercise";
    }

    function setError(message) {
        $("#entity-list").innerHTML = `<p class="entity-list-empty">${esc(message)}</p>`;
        $("#relationship-detail").innerHTML = `<div class="detail-empty">Could not load database relationships: ${esc(message)}</div>`;
    }

    function renderTabs() {
        root.querySelectorAll("[data-browser-mode]").forEach((button) => {
            const active = button.dataset.browserMode === state.mode;
            button.classList.toggle("is-active", active);
            button.setAttribute("aria-selected", String(active));
            const count = button.querySelector("[data-count]");
            if (!count) return;
            const mode = button.dataset.browserMode;
            const value = mode === "exercises"
                ? (state.counts.guidance === undefined && state.counts.learnerExercises === undefined
                    ? undefined
                    : Number(state.counts.guidance || 0) + Number(state.counts.learnerExercises || 0))
                : state.counts[mode];
            count.textContent = value ?? "—";
        });
    }

    function renderFilters(wordTypes = []) {
        const controls = [];
        if (state.mode === "words") {
            controls.push({
                key: "wordType",
                label: "Word type",
                value: state.wordType,
                options: [["all", "All word types"], ...wordTypes.map((type) => [type.slug, type.name])],
            });
        } else if (state.mode === "exercises") {
            controls.push({
                key: "exerciseSource",
                label: "Relationship source",
                value: state.exerciseSource,
                options: [["all", "Guidance + learner exercises"], ["guidance", "Guidance blueprints"], ["learner", "Learner exercises"]],
            });
        }
        $("#entity-filter-controls").innerHTML = controls.map((control) => `
            <label class="entity-filter"><span>${esc(control.label)}</span>
                <select data-explorer-filter="${esc(control.key)}" aria-label="${esc(control.label)}">
                    ${control.options.map(([value, label]) => `<option value="${esc(value)}" ${control.value === value ? "selected" : ""}>${esc(label)}</option>`).join("")}
                </select>
            </label>`).join("");
    }

    function renderList() {
        const labels = { words: "Base words", rules: "Grammar rules", exercises: "Exercises" };
        $("#browser-title").textContent = labels[state.mode];
        const stubCount = state.mode === "words" ? Number(state.counts.pendingStubs || 0) : 0;
        $("#browser-count").textContent = `${state.items.length} of ${state.total} items`
            + (stubCount ? ` · ${countLabel(stubCount, "pending stub")}` : "");
        $("#entity-list").innerHTML = state.items.length ? state.items.map((item) => {
            const type = itemType(item);
            const id = item.id;
            const selected = state.selected?.type === type && state.selected?.id === id;
            const title = item.title || item.name || "Untitled";
            const badge = type === "guidance" ? "Guidance" : type === "exercise" ? (item.status || "Learner")
                : type === "word" && item.isStub ? "Stub" : "";
            const subtitle = [item.subtitle || "", item.senseHint ? `sense: ${item.senseHint}` : ""]
                .filter(Boolean).join(" · ");
            return `<button type="button" class="entity-list-button ${selected ? "is-selected" : ""}"
                data-open-type="${esc(type)}" data-open-id="${esc(id)}">
                <span class="entity-main"><span class="entity-name">${esc(title)}</span>
                    <span class="entity-subtitle">${esc(subtitle)}</span></span>
                <span class="entity-count" title="${esc(badge)}">${esc(badge || "›")}</span>
            </button>`;
        }).join("") : `<p class="entity-list-empty">${emptyListMessage()}</p>`;
        const more = $("#load-more-entities");
        more.hidden = state.items.length >= state.total;
        more.disabled = false;
        more.textContent = "Load more";
    }

    function emptyListMessage() {
        if (state.query) return "No matching database records.";
        if (state.mode === "words") return "No base words are stored yet. Add reviewed lexicon data to see words here.";
        if (state.mode === "rules") return "No grammar rules are stored yet.";
        if (state.exerciseSource === "guidance") return "No guidance blueprints are stored yet.";
        if (state.exerciseSource === "learner") return "No learner exercise instances have been generated yet.";
        return "No guidance blueprints or learner exercises are stored yet.";
    }

    async function loadCatalog(append = false) {
        const version = ++state.requestVersion;
        if (!append) {
            state.offset = 0;
            state.items = [];
            $("#entity-list").innerHTML = '<p class="entity-list-empty">Loading records…</p>';
        } else {
            $("#load-more-entities").disabled = true;
            $("#load-more-entities").textContent = "Loading…";
        }
        const params = new URLSearchParams({
            mode: state.mode,
            query: state.query,
            wordType: state.mode === "words" ? state.wordType : "all",
            exerciseSource: state.exerciseSource,
            offset: String(state.offset),
            limit: String(state.limit),
        });
        try {
            const data = await getJson(`/api/admin/exercise-relationships?${params}`);
            if (version !== state.requestVersion) return;
            state.total = data.total;
            state.counts = data.counts;
            state.items = append ? [...state.items, ...data.items] : data.items;
            state.offset = state.items.length;
            renderTabs();
            renderFilters(data.wordTypes || []);
            renderList();
            if (!data.exerciseStorageReady) {
                $("#browser-count").textContent += " · exercise tables unavailable";
            }
        } catch (error) {
            if (version === state.requestVersion) setError(error.message);
        }
    }

    function openLink(type, id, label, subtitle = "") {
        return `<button type="button" class="entity-pill entity-pill-${esc(type)}" data-open-type="${esc(type)}" data-open-id="${esc(id)}">
            <strong>${esc(label)}</strong>${subtitle ? `<small>${esc(subtitle)}</small>` : ""}</button>`;
    }

    function card(title, count, content, wide = false) {
        return `<section class="relation-card ${wide ? "is-wide" : ""}">
            <header class="relation-card-head"><h3>${esc(title)}</h3><span>${esc(count)}</span></header>
            <div class="relation-card-body">${content || '<p class="entity-list-empty">No linked records yet.</p>'}</div>
        </section>`;
    }

    function linkList(items, type, empty = "No linked records yet.") {
        if (!items?.length) return `<p class="entity-list-empty">${esc(empty)}</p>`;
        return `<div class="entity-pill-list">${items.map((item) => openLink(type, item.id, item.title, item.subtitle || "")).join("")}</div>`;
    }

    function renderWord(detail) {
        const translation = detail.translations?.length ? detail.translations.join(" · ") : "No translations stored";
        const rows = detail.forms?.length ? `<div class="relation-table-wrap"><table class="relation-table"><thead><tr><th>Rule</th><th>Row</th><th>Form</th></tr></thead><tbody>${detail.forms.map((form) => {
            const rule = detail.rules.find((item) => item.id === form.ruleId);
            return `<tr><td>${esc(rule?.title || "")}</td><td>${esc(form.row)}</td><td>${esc(form.value)}</td></tr>`;
        }).join("")}</tbody></table></div>` : "";
        const sentences = detail.sentenceSegments?.length ? detail.sentenceSegments.map((sentence) => `
            <article class="sentence-example"><div class="sentence-line">${sentence.segments.map((segment) =>
                `<button type="button" class="sentence-token ${segment.baseWordId === detail.id ? "sentence-target" : ""}"
                    data-open-type="word" data-open-id="${esc(segment.baseWordId)}"
                    title="Surface form: ${esc(segment.text)} · Base form: ${esc(segment.baseWord)}"
                    aria-label="${esc(segment.text)}, base form ${esc(segment.baseWord)}">${esc(segment.text)}</button>`
            ).join(" ")}</div><div class="sentence-meta"><span>${esc(sentence.ruleName)}</span>
            <span>Click a token to follow its base-word link</span></div></article>`).join("") : "";
        const guidance = detail.guidanceBlueprints || [];
        const wordMeta = [detail.subtitle,
            detail.senseHint ? `sense: ${detail.senseHint}` : "",
            detail.isStub ? "Stub · pending sentence_stub processing" : "",
            translation].filter(Boolean).join(" · ");
        return `${detailHeader("BASE WORD", detail.title, wordMeta, [
            [detail.rules.length, "rule assignments"], [detail.forms.length, "forms"],
            [detail.sentenceSegments.length, "sentence segments"], [detail.learnerExercises.length, "linked learner exercises"],
            ...(detail.isStub ? [[1, "pending stub"]] : []),
        ])}
        <div class="detail-grid">
            ${card("Assigned rules", countLabel(detail.rules.length, "rule"), linkList(detail.rules, "rule"))}
            ${card("Stored forms", countLabel(detail.forms.length, "form"), rows)}
            ${card("Guidance blueprints on assigned rules", countLabel(guidance.length, "blueprint"), linkList(guidance, "guidance"), true)}
            ${card("Persisted learner exercises referencing this word", countLabel(detail.learnerExercises.length, "exercise"), linkList(detail.learnerExercises, "exercise"), true)}
            ${card("Sentence occurrences", countLabel(detail.sentenceSegments.length, "segment"), sentences, true)}
        </div>
        ${(detail.learnerExerciseDetails || []).length ? `
        <section class="word-exercises-full" aria-label="All learner exercises for ${esc(detail.title)}">
            <div class="word-exercises-full-head">
                <h3>All learner exercises — full content</h3>
                <span>${countLabel(detail.learnerExerciseDetails.length, "exercise")} · scroll to browse every one; no need to open them one by one</span>
            </div>
            ${detail.learnerExerciseDetails.map(renderWordExerciseFull).join("")}
        </section>` : ""}`;
    }

    function renderRule(detail) {
        const rowMarkup = detail.rows.map((row) => `<div class="rule-row"><strong>${esc(row.title)}</strong><small>Table ${esc(row.table)} · position ${esc(row.position + 1)}</small></div>`).join("");
        const sentenceMarkup = detail.sentences.map((sentence) => `<article class="sentence-example"><div class="sentence-line">${esc(sentence.title)}</div></article>`).join("");
        const stepMarkup = detail.lessonSteps.map((step) => `<div class="rule-row"><strong>${esc(step.lesson)} · ${esc(step.title)}</strong><small>${esc(step.key)}</small></div>`).join("");
        return `${detailHeader("GRAMMAR RULE", detail.title, `${detail.subtitle}${detail.description ? ` · ${detail.description}` : ""}`, [
            [detail.words.length, "assigned words"], [detail.rows.length, "rows"],
            [detail.guidanceBlueprints.length, "guidance blueprints"], [detail.learnerExercises.length, "learner exercises"],
        ])}
        <div class="detail-grid">
            ${card("Assigned base words", countLabel(detail.words.length, "word"), linkList(detail.words, "word"))}
            ${card("Rule rows", countLabel(detail.rows.length, "row"), rowMarkup ? `<div class="rule-row-list">${rowMarkup}</div>` : "")}
            ${card("Guidance blueprints", countLabel(detail.guidanceBlueprints.length, "blueprint"), linkList(detail.guidanceBlueprints, "guidance"), true)}
            ${card("Persisted learner exercises", countLabel(detail.learnerExercises.length, "exercise"), linkList(detail.learnerExercises, "exercise"), true)}
            ${card("Lesson steps", countLabel(detail.lessonSteps.length, "step"), stepMarkup ? `<div class="rule-row-list">${stepMarkup}</div>` : "")}
            ${card("Canonical sentences", countLabel(detail.sentences.length, "sentence"), sentenceMarkup, true)}
        </div>`;
    }

    function renderGuidance(detail) {
        const types = (detail.wordTypes || []).map((item) => `<span class="mini-tag">${esc(item)}</span>`).join(" ");
        const example = detail.example ? `<pre class="relationship-code">${esc(JSON.stringify(detail.example, null, 2))}</pre>` : '<p class="entity-list-empty">No illustrative example is stored in this blueprint.</p>';
        return `${detailHeader("RULE-SCOPED GUIDANCE · NOT A LEARNER EXERCISE", detail.title, `${detail.ruleName} · ${detail.kind}`, [
            [detail.priority || "—", "priority"], [detail.templateVersion, "template version"],
        ])}
        <div class="detail-grid">
            ${card("Owner rule", "1 rule", openLink("rule", detail.ruleId, detail.ruleName, detail.category))}
            ${card("Applicable word types", countLabel((detail.wordTypes || []).length, "type"), types || "No word-type guidance specified")}
            ${card("Rationale", "Guidance", detail.rationale ? `<p>${esc(detail.rationale)}</p>` : "No rationale stored")}
            ${card("Generation instructions", "Guidance", detail.generationInstructions || detail.instructions ? `<p>${esc(detail.generationInstructions || detail.instructions)}</p>` : "No generation instructions stored", true)}
            ${card("Illustrative example", "Not persisted learner data", example, true)}
            ${card("Other blueprints on this rule", countLabel(detail.guidanceBlueprints.length, "blueprint"), linkList(detail.guidanceBlueprints.filter((item) => item.id !== detail.id), "guidance"), true)}
            ${card("Persisted learner exercises", countLabel(detail.learnerExercises.length, "exercise"), linkList(detail.learnerExercises, "exercise"), true)}
        </div>`;
    }

    function exerciseCards(detail, { includeWords = true, compact = false } = {}) {
        const cells = detail.cells.map((cell) => {
            const parts = (cell.parts || []).map((part) => `<span class="mini-tag">${esc(part.role)}: ${esc(part.value)}${part.mode ? ` · ${esc(part.mode)}` : ""}${part.options?.length ? ` · options: ${esc(part.options.join(", "))}` : ""}</span>`).join(" ");
            return `<tr><td>${esc(cell.row_label || "")}</td><td>${esc(cell.column_label || "")}</td><td>${esc(cell.value)}</td><td>${esc(cell.translation || "")}</td><td>${parts}${cell.sentence ? `<small>${esc(cell.sentence)}</small>` : ""}</td></tr>`;
        }).join("");
        const items = detail.items.map((item) => {
            const options = (item.options || []).map((option) => `${option.key}: ${option.text || ""}${option.translation ? ` (${option.translation})` : ""}`).join(" · ");
            const prompt = item.prompt_text || item.sentence || item.wrong_sentence_text || "";
            const target = item.target_text ? `Blanked segment: ${item.target_text}` : "";
            return `<tr><td>${esc(item.position + 1)}</td><td>${esc(item.prompt_kind)}</td><td>${esc(prompt)}${target ? `<small>${esc(target)}</small>` : ""}${options ? `<small>Choices: ${esc(options)}</small>` : ""}</td><td>${esc(item.response_kind)}</td><td>${esc(item.answer_text || item.correct_option_key || "")}</td></tr>`;
        }).join("");
        const pairs = detail.pairs.map((pair) => `<tr><td>${esc(pair.position + 1)}</td><td>${esc(pair.word_snapshot)}</td><td>${esc(pair.translation_snapshot)}</td></tr>`).join("");
        const table = (heads, body) => body ? `<div class="relation-table-wrap"><table class="relation-table"><thead><tr>${heads.map((head) => `<th>${esc(head)}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>` : "";
        const cards = [];
        if (includeWords) cards.push(card("Words referenced by this exercise", countLabel((detail.words || []).length, "word"), linkList(detail.words, "word"), true));
        if (!compact || detail.cells.length) cards.push(card("Stored table cells", countLabel(detail.cells.length, "cell"), table(["Row", "Column", "Value", "Translation", "Parts / sentence"], cells), true));
        if (!compact || detail.items.length) cards.push(card("Exercise items", countLabel(detail.items.length, "item"), table(["#", "Prompt", "Prompt data", "Response", "Answer/key"], items), true));
        if (!compact || detail.pairs.length) cards.push(card("Translation pairs", countLabel(detail.pairs.length, "pair"), table(["#", "Word", "Translation"], pairs), true));
        return `<div class="detail-grid">${cards.join("")}</div>`;
    }

    function renderExercise(detail) {
        return `${detailHeader("PERSISTED LEARNER EXERCISE", detail.title, `${detail.kind} · ${detail.status}`, [
            [detail.items.length, "items"], [detail.cells.length, "stored cells"], [detail.pairs.length, "pairs"],
        ])}
        <div class="tree-root-context"><span>Owner rule</span>${openLink("rule", detail.ruleId, detail.ruleName)}<span>Lesson step</span><strong>${esc(detail.lessonName)} · ${esc(detail.stepTitle)} (${esc(detail.stepKey)})</strong></div>
        ${exerciseCards(detail)}`;
    }

    function renderWordExerciseFull(detail) {
        const meta = [
            detail.kind, detail.status,
            `${detail.lessonName || ""} · ${detail.stepTitle || ""} (${detail.stepKey || ""})`,
        ].filter(Boolean).join(" · ");
        return `<article class="word-exercise-full" id="word-exercise-${esc(detail.id)}">
            <header class="word-exercise-head">
                <div><h3>${esc(detail.title)}</h3><p>${esc(meta)}</p></div>
                <div class="word-exercise-head-side">
                    <span>${openLink("rule", detail.ruleId, detail.ruleName)}</span>
                    <span>${openLink("exercise", detail.id, "Open single view", detail.kind)}</span>
                </div>
            </header>
            ${exerciseCards(detail, { includeWords: false, compact: true })}
        </article>`;
    }

    function detailHeader(kicker, title, description, stats) {
        return `<header class="detail-heading"><div><p class="detail-kicker">${esc(kicker)}</p><h2>${esc(title)}</h2><p class="detail-description">${esc(description || "")}</p></div>
            <div class="detail-stats">${stats.map(([value, label]) => `<span class="detail-stat"><strong>${esc(value)}</strong> ${esc(label)}</span>`).join("")}</div></header>`;
    }

    function renderDetail(detail) {
        if (detail.type === "word") return renderWord(detail);
        if (detail.type === "rule") return renderRule(detail);
        if (detail.type === "guidance") return renderGuidance(detail);
        if (detail.type === "exercise") return renderExercise(detail);
        return '<div class="detail-empty">This database record is not supported by the explorer.</div>';
    }

    async function openEntity(type, id) {
        state.selected = { type, id };
        renderList();
        $("#relationship-detail").innerHTML = '<div class="detail-empty">Loading this record and its real relationships…</div>';
        try {
            const params = new URLSearchParams({ type, id });
            const detail = await getJson(`/api/admin/exercise-relationships/detail?${params}`);
            $("#relationship-detail").innerHTML = renderDetail(detail);
            $("#relationship-detail").scrollTop = 0;
        } catch (error) {
            $("#relationship-detail").innerHTML = `<div class="detail-empty">${esc(error.message)}</div>`;
        }
    }

    root.addEventListener("click", (event) => {
        const modeButton = event.target.closest("[data-browser-mode]");
        if (modeButton) {
            state.mode = modeButton.dataset.browserMode;
            state.selected = null;
            $("#relationship-detail").innerHTML = '<div class="detail-empty">Select a database record to explore its connections.</div>';
            renderTabs();
            loadCatalog();
            return;
        }
        const link = event.target.closest("[data-open-type][data-open-id]");
        if (link) openEntity(link.dataset.openType, link.dataset.openId);
        if (event.target.closest("#load-more-entities")) loadCatalog(true);
    });

    root.addEventListener("change", (event) => {
        const filter = event.target.closest("[data-explorer-filter]");
        if (!filter) return;
        if (filter.dataset.explorerFilter === "wordType") state.wordType = filter.value;
        if (filter.dataset.explorerFilter === "exerciseSource") state.exerciseSource = filter.value;
        loadCatalog();
    });

    let searchTimer;
    $("#entity-search").addEventListener("input", (event) => {
        clearTimeout(searchTimer);
        state.query = event.target.value.trim();
        searchTimer = setTimeout(() => loadCatalog(), 250);
    });

    loadCatalog();
})();
