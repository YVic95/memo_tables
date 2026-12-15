(() => {
    const request = async (url, options = {}) => {
        const response = await fetch(url, {
            ...options,
            headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        });
        const body = await response.json();
        if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
        return body;
    };

    const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[char]));

    function init(root = document) {
        const app = root.querySelector("#lesson-mapping-app");
        if (!app || app.dataset.initialized) return;
        app.dataset.initialized = "true";
        const list = app.querySelector("#lesson-mapping-lessons");
        const layout = app;
        const toggleLessons = app.querySelector("#mapping-toggle-lessons");
        const detail = app.querySelector("#lesson-mapping-detail");
        const status = app.querySelector("#lesson-mapping-status");
        const approvalModal = app.querySelector("#mapping-approve-modal-overlay");
        let current = null;

        const showStatus = (text, isError = false) => {
            status.textContent = text;
            status.classList.toggle("error-message", isError);
        };

        const setGlobalLoader = (active) => {
            document.getElementById("loader")?.classList.toggle("htmx-request", active);
        };

        const badge = (coverage) => {
            const names = { unreviewed: "Needs review", pending: "Rule link needed", complete: "Complete" };
            return `<span class="mapping-badge mapping-${escapeHtml(coverage.status)}">${names[coverage.status] || "Needs review"} · ${coverage.accounted_steps}/${coverage.total_steps}</span>`;
        };

        const stepStatusLabel = (value) => ({
            unreviewed: "⚠ Unreviewed",
            needs_rule: "⚠ Rule link needed",
            linked: "✓ Saved rule link",
            no_rule: "⊘ Saved: no rule needed",
        }[value] || value);

        const savedDecisionSummary = (step) => {
            if (step.status === "linked") {
                return `<section class="mapping-saved-decision">
                    <h4>Saved rule link</h4>
                    <strong>${escapeHtml(step.linked_rule_name)}</strong>
                    ${step.linked_rule_description ? `<p>${escapeHtml(step.linked_rule_description)}</p>` : ""}
                </section>`;
            }
            if (step.status === "no_rule") {
                return `<section class="mapping-saved-decision mapping-saved-no-rule">
                    <h4>Saved decision</h4><p>No dedicated grammar rule is needed for this step.</p>
                </section>`;
            }
            return "";
        };

        async function loadLessons(selectedId = null) {
            const lessons = await request("/api/admin/lesson-rule-mapping/lessons");
            list.innerHTML = lessons.length ? lessons.map((lesson) => `
                <button class="mapping-lesson-button ${lesson.id === selectedId ? "selected" : ""}" data-lesson-id="${escapeHtml(lesson.id)}" title="${escapeHtml(`${lesson.lesson_order}. ${lesson.name} · ${lesson.native_language} → ${lesson.target_language}`)}" aria-label="${escapeHtml(`${lesson.lesson_order}. ${lesson.name}; ${lesson.native_language} to ${lesson.target_language}; ${lesson.coverage.accounted_steps} of ${lesson.coverage.total_steps} steps accounted for`)}">
                    <span class="mapping-lesson-number" aria-hidden="true">${escapeHtml(lesson.lesson_order)}</span>
                    <span class="mapping-lesson-details">
                        <strong>${escapeHtml(lesson.lesson_order)}. ${escapeHtml(lesson.name)}</strong>
                        <small>${escapeHtml(lesson.native_language)} → ${escapeHtml(lesson.target_language)}</small>
                        ${badge(lesson.coverage)}
                    </span>
                </button>`).join("") : "<p>No imported lessons found.</p>";
        }

        async function chooseLesson(id) {
            current = null;
            detail.innerHTML = "<p>Loading lesson…</p>";
            showStatus("Loading lesson and global rule catalog…");
            try {
                const lesson = await request(`/api/admin/lesson-rule-mapping/lessons/${id}`);
                current = { lesson, snapshotToken: null, conversationId: null, decisions: null, discussions: {} };
                renderLesson();
                showStatus("Lesson loaded. Analyze it to draft a complete mapping.");
                await loadLessons(id);
            } catch (error) {
                detail.replaceChildren();
                showStatus(error.message, true);
            }
        }

        function renderLesson() {
            if (!current) return;
            const { lesson, decisions } = current;
            detail.innerHTML = `
                <header class="mapping-lesson-header">
                    <div><h2>${escapeHtml(lesson.lesson_order)}. ${escapeHtml(lesson.name)}</h2>
                    <p>${escapeHtml(lesson.language_pair.native_language)} → ${escapeHtml(lesson.language_pair.target_language)} · ${lesson.steps.length} steps</p>
                    <p class="mapping-language-guidance">Write rule names, explanations, rationales, and discussion in ${escapeHtml(lesson.language_pair.native_language)}. ${escapeHtml(lesson.language_pair.target_language)} is the language being studied.</p></div>
                    ${badge(lesson.coverage)}
                </header>
                <div class="mapping-step-review-layout">
                <div class="mapping-step-review-list">
                ${lesson.steps.map((step) => {
                    const decision = decisions?.find((item) => item.step_number === step.step_number);
                    const discussion = current.discussions[step.step_number] || { history: [] };
                    const expandedStep = current.openStepNumber ?? lesson.steps[0]?.step_number;
                    const expanded = step.step_number === expandedStep ? "open" : "";
                    return `<details class="mapping-step" data-step-number="${step.step_number}" ${expanded}>
                        <summary class="mapping-step-heading"><span class="mapping-step-number">${step.step_number}</span>
                            <div><h3>${escapeHtml(step.title)}</h3><small>${escapeHtml(step.word_category)}${step.status === "linked" ? ` · Saved: ${escapeHtml(step.linked_rule_name)}` : step.status === "no_rule" ? " · Saved: no rule needed" : ""}</small></div>
                            <span class="mapping-step-status mapping-${escapeHtml(step.status)}">${stepStatusLabel(step.status)}</span>
                        </summary>
                        <div class="mapping-step-content">${step.description ? `<p>${escapeHtml(step.description)}</p>` : ""}
                        ${decision ? decisionEditor(step, decision) : ""}
                        ${!decisions ? savedDecisionSummary(step) : ""}
                        ${decisions ? `<section class="mapping-chat mapping-step-chat">
                            <h4>Discuss and revise this step</h4>
                            <div class="mapping-chat-history" aria-live="polite">${discussion.history.map((item) => `<p class="chat-${escapeHtml(item.role)}"><strong>${item.role === "user" ? "You" : "Agent"}:</strong> ${escapeHtml(item.content)}</p>`).join("")}</div>
                            <label>Message about this step<textarea data-step-chat-input="${step.step_number}" rows="3" maxlength="4000" placeholder="Ask about or request a revision for this step…"></textarea></label>
                            <button type="button" data-step-chat-send="${step.step_number}">Discuss and revise this step</button>
                        </section>` : ""}</div>
                    </details>`;
                }).join("")}
                </div>
                <aside id="mapping-step-context" class="mapping-step-context"></aside>
                </div>
                <div class="mapping-actions">
                    <button id="mapping-analyze" type="button">${decisions ? "Analyze again" : "Analyze lesson"}</button>
                    ${decisions ? `<button id="mapping-approve" type="button">Approve and save complete mapping</button>` : ""}
                </div>
                `;

            const activeStep = lesson.steps.find((step) => step.step_number === current.openStepNumber)
                || lesson.steps[0];
            if (activeStep) renderStepContext(lesson, activeStep);

            detail.querySelector("#mapping-analyze").addEventListener("click", analyze);
            detail.querySelectorAll(".mapping-step").forEach((step) => step.addEventListener("toggle", () => {
                if (step.open) {
                    detail.querySelectorAll(".mapping-step").forEach((other) => {
                        if (other !== step) other.open = false;
                    });
                    current.openStepNumber = Number(step.dataset.stepNumber);
                    const selectedStep = current.lesson.steps.find((item) => item.step_number === current.openStepNumber);
                    if (selectedStep) renderStepContext(current.lesson, selectedStep);
                } else if (!detail.querySelector(".mapping-step[open]")) {
                    step.open = true;
                }
            }));
            if (decisions) {
                detail.querySelectorAll("[data-decision-field]").forEach((input) => {
                    input.addEventListener("input", () => updateEditorVisibility(input.closest(".mapping-step")));
                    input.addEventListener("change", () => updateEditorVisibility(input.closest(".mapping-step")));
                });
                detail.querySelectorAll(".mapping-step").forEach(updateEditorVisibility);
                detail.querySelectorAll("[data-step-chat-send]").forEach((button) => {
                    button.addEventListener("click", () => sendMessage(Number(button.dataset.stepChatSend)));
                });
                detail.querySelector("#mapping-approve").addEventListener("click", approve);
            }
        }

        function formatStepTime(milliseconds) {
            const totalSeconds = Math.floor(milliseconds / 1000);
            const minutes = Math.floor(totalSeconds / 60);
            const seconds = totalSeconds % 60;
            return `${minutes}:${String(seconds).padStart(2, "0")}`;
        }

        function renderStepContext(lesson, step) {
            const context = detail.querySelector("#mapping-step-context");
            if (!context) return;
            const startMs = step.timings?.[0]?.start_ms;
            const startLabel = Number.isFinite(startMs) ? formatStepTime(startMs) : null;
            const scenarioMarkdown = lesson.scenario_markdown || "Scenario Markdown is unavailable for this lesson.";
            context.innerHTML = `
                <section class="mapping-context-video">
                    <h3>Lesson source video</h3>
                    ${startLabel !== null
                        ? `<a href="#" class="mapping-play-step" data-play-step>Play from step ${step.step_number} · ${startLabel}</a>`
                        : `<p class="mapping-video-status">No video start time is recorded for this step.</p>`}
                    <div class="mapping-video-holder">
                        <p class="mapping-video-placeholder" data-video-placeholder>Choose “Play from step” to load the video at this step.</p>
                        <video controls preload="none" playsinline hidden aria-label="Lesson source video"></video>
                    </div>
                    <p class="mapping-video-status" data-video-status role="status" aria-live="polite"></p>
                </section>
                <section class="mapping-context-markdown">
                    <h3>Source scenario</h3>
                    <div class="mapping-scenario-markdown">${typeof markdownToHtml === "function" ? markdownToHtml(scenarioMarkdown) : `<pre>${escapeHtml(scenarioMarkdown)}</pre>`}</div>
                </section>`;

            const markdownPanel = context.querySelector(".mapping-scenario-markdown");
            const matchingHeading = [...markdownPanel.querySelectorAll("h2, h3")].find((heading) => {
                const match = heading.textContent.trim().match(/^step\s+(\d+)\b/i);
                return match && Number(match[1]) === step.step_number;
            });
            if (matchingHeading) {
                matchingHeading.classList.add("mapping-active-step-heading");
                requestAnimationFrame(() => {
                    const panelRect = markdownPanel.getBoundingClientRect();
                    const headingRect = matchingHeading.getBoundingClientRect();
                    markdownPanel.scrollTo({
                        top: markdownPanel.scrollTop + headingRect.top - panelRect.top - markdownPanel.clientHeight * 0.2,
                        behavior: "smooth",
                    });
                });
            }

            const playLink = context.querySelector("[data-play-step]");
            if (playLink) {
                playLink.addEventListener("click", (event) => {
                    event.preventDefault();
                    void playStepVideo(lesson, step, context);
                });
            }
        }

        async function playStepVideo(lesson, step, context) {
            const video = context.querySelector("video");
            const placeholder = context.querySelector("[data-video-placeholder]");
            const statusMessage = context.querySelector("[data-video-status]");
            const startMs = step.timings?.[0]?.start_ms;
            try {
                statusMessage.textContent = "Loading source video…";
                if (!current.videoAssetUrl) {
                    const videoLesson = await request(`/api/admin/video-lessons/${encodeURIComponent(lesson.id)}`);
                    const videoAsset = videoLesson.assets.find((asset) => asset.kind === "video");
                    if (!videoAsset) throw new Error("This lesson has no source video.");
                    current.videoAssetUrl = `/api/admin/video-lessons/${encodeURIComponent(lesson.id)}/assets/${encodeURIComponent(videoAsset.id)}`;
                }

                if (!video.src || !video.src.endsWith(current.videoAssetUrl)) {
                    video.src = current.videoAssetUrl;
                    video.hidden = false;
                    placeholder.hidden = true;
                    video.load();
                    if (video.readyState < 1) {
                        await new Promise((resolve, reject) => {
                            video.addEventListener("loadedmetadata", resolve, { once: true });
                            video.addEventListener("error", () => reject(new Error("The source video could not be loaded.")), { once: true });
                        });
                    }
                }

                video.currentTime = startMs / 1000;
                statusMessage.textContent = `Starting at ${formatStepTime(startMs)}.`;
                try {
                    await video.play();
                } catch (_playError) {
                    statusMessage.textContent = `Video loaded at ${formatStepTime(startMs)}. Press play to start.`;
                }
            } catch (error) {
                statusMessage.textContent = error.message || "Unable to load the source video.";
                video.hidden = true;
                placeholder.hidden = false;
            }
        }

        function decisionEditor(step, decision) {
            const rules = current.lesson.rules;
            const categories = current.lesson.categories.filter((cat) => cat.id === step.word_category_id);
            const canonicalRules = current.lesson.canonical_rules.filter((rule) =>
                rule.word_category_id === step.word_category_id || rule.secondary_word_category_id === step.word_category_id,
            );
            const newRule = decision.new_rule || {};
            const newCanonical = newRule.new_canonical_rule || {};
            const canonicalMode = newCanonical.name ? "new" : "existing";
            return `<div class="mapping-decision-editor">
                <label>Recommendation
                    <select data-decision-field="outcome" data-step="${step.step_number}">
                        <option value="existing_rule" ${decision.outcome === "existing_rule" ? "selected" : ""}>Link existing rule</option>
                        <option value="new_rule" ${decision.outcome === "new_rule" ? "selected" : ""}>Propose new rule</option>
                        <option value="no_rule" ${decision.outcome === "no_rule" ? "selected" : ""}>No dedicated rule needed</option>
                    </select>
                </label>
                <div data-editor-part="existing">
                    <label>Existing rule<select data-decision-field="existing_rule_key" data-step="${step.step_number}">
                        ${rules.map((rule) => `<option value="${rule.key}" ${decision.existing_rule_key === rule.key ? "selected" : ""}>${escapeHtml(rule.name)} · ${escapeHtml(rule.word_category)}</option>`).join("")}
                    </select></label>
                </div>
                <div data-editor-part="new">
                    <label>New rule name<input data-decision-field="new_name" data-step="${step.step_number}" value="${escapeHtml(newRule.name)}" maxlength="255"></label>
                    <label>Explanation<textarea data-decision-field="new_description" data-step="${step.step_number}" rows="3">${escapeHtml(newRule.description)}</textarea></label>
                    <label>Word category<select data-decision-field="category_key" data-step="${step.step_number}">
                        ${categories.map((category) => `<option value="${category.key}" ${newRule.category_key === category.key ? "selected" : ""}>${escapeHtml(category.name)}</option>`).join("")}
                    </select></label>
                    <label>Canonical rule source<select data-decision-field="canonical_mode" data-step="${step.step_number}">
                        <option value="existing" ${canonicalMode === "existing" ? "selected" : ""}>Use existing canonical rule</option>
                        <option value="new" ${canonicalMode === "new" ? "selected" : ""}>Draft a new canonical rule</option>
                    </select></label>
                    <div data-editor-part="canonical-existing">
                        <label>Existing canonical<select data-decision-field="canonical_rule_key" data-step="${step.step_number}">
                            ${canonicalRules.map((rule) => `<option value="${rule.key}" ${newRule.canonical_rule_key === rule.key ? "selected" : ""}>${escapeHtml(rule.name)} · ${escapeHtml(rule.level)}</option>`).join("")}
                        </select></label>
                    </div>
                    <div data-editor-part="canonical-new">
                        <label>Canonical rule name<input data-decision-field="canonical_name" data-step="${step.step_number}" value="${escapeHtml(newCanonical.name)}" maxlength="255"></label>
                        <label>Canonical description<textarea data-decision-field="canonical_description" data-step="${step.step_number}" rows="3">${escapeHtml(newCanonical.description)}</textarea></label>
                        <label>Estimated CEFR level<select data-decision-field="canonical_level" data-step="${step.step_number}">
                            ${["A1", "A2", "B1", "B2", "C1", "C2"].map((level) => `<option value="${level}" ${newCanonical.level === level ? "selected" : ""}>${level}</option>`).join("")}
                        </select></label>
                    </div>
                </div>
                <label>Rationale<textarea data-decision-field="rationale" data-step="${step.step_number}" rows="2">${escapeHtml(decision.rationale)}</textarea></label>
            </div>`;
        }

        function updateEditorVisibility(article) {
            const outcome = article.querySelector('[data-decision-field="outcome"]').value;
            article.querySelector('[data-editor-part="existing"]').hidden = outcome !== "existing_rule";
            article.querySelector('[data-editor-part="new"]').hidden = outcome !== "new_rule";
            const canonicalMode = article.querySelector('[data-decision-field="canonical_mode"]')?.value;
            const canonicalExisting = article.querySelector('[data-editor-part="canonical-existing"]');
            const canonicalNew = article.querySelector('[data-editor-part="canonical-new"]');
            if (canonicalExisting) canonicalExisting.hidden = outcome !== "new_rule" || canonicalMode !== "existing";
            if (canonicalNew) canonicalNew.hidden = outcome !== "new_rule" || canonicalMode !== "new";
        }

        function captureDecisions() {
            if (!current.decisions) return [];
            return current.lesson.steps.map((step) => {
                const article = detail.querySelector(`[data-step-number="${step.step_number}"]`);
                const previous = current.decisions.find((item) => item.step_number === step.step_number);
                const value = (name) => article.querySelector(`[data-decision-field="${name}"]`)?.value || "";
                const outcome = value("outcome") || previous.outcome;
                const decision = { step_number: step.step_number, outcome, rationale: value("rationale") };
                if (outcome === "existing_rule") decision.existing_rule_key = value("existing_rule_key");
                if (outcome === "new_rule") {
                    const newRule = {
                        name: value("new_name"),
                        description: value("new_description"),
                        category_key: value("category_key"),
                    };
                    if (value("canonical_mode") === "new") {
                        newRule.new_canonical_rule = {
                            name: value("canonical_name"),
                            description: value("canonical_description"),
                            level: value("canonical_level"),
                        };
                    } else {
                        newRule.canonical_rule_key = value("canonical_rule_key");
                    }
                    decision.new_rule = newRule;
                }
                return decision;
            });
        }

        async function analyze() {
            if (!current) return;
            showStatus("Analyzing Markdown, ordered steps, and the global rule catalog…");
            setGlobalLoader(true);
            const conversationId = crypto.randomUUID();
            try {
                const result = await request(`/api/admin/lesson-rule-mapping/lessons/${current.lesson.id}/analyze`, {
                    method: "POST",
                    body: JSON.stringify({ conversation_id: conversationId }),
                });
                current.lesson = result.lesson;
                current.decisions = result.decisions;
                current.snapshotToken = result.snapshot_token;
                current.conversationId = conversationId;
                current.discussions = {};
                current.openStepNumber = current.lesson.steps[0]?.step_number;
                renderLesson();
                showStatus(result.assistant_message);
            } catch (error) {
                showStatus(error.message, true);
            } finally {
                setGlobalLoader(false);
            }
        }

        async function sendMessage(stepNumber) {
            const textarea = detail.querySelector(`[data-step-chat-input="${stepNumber}"]`);
            const message = textarea.value.trim();
            if (!message) return;
            const previousDecisions = captureDecisions();
            const discussion = current.discussions[stepNumber] || {
                conversationId: crypto.randomUUID(),
                history: [],
            };
            current.discussions[stepNumber] = discussion;
            current.decisions = previousDecisions;
            current.openStepNumber = stepNumber;
            showStatus(`Reviewing your message about step ${stepNumber}…`);
            try {
                const result = await request(`/api/admin/lesson-rule-mapping/lessons/${current.lesson.id}/chat`, {
                    method: "POST",
                    body: JSON.stringify({
                        conversation_id: discussion.conversationId,
                        focused_step_number: stepNumber,
                        snapshot_token: current.snapshotToken,
                        message,
                        history: discussion.history.slice(-30),
                        decisions: previousDecisions,
                    }),
                });
                current.decisions = result.decisions;
                discussion.history = [...discussion.history, { role: "user", content: message }, { role: "assistant", content: result.assistant_message }].slice(-30);
                renderLesson();
                showStatus(result.assistant_message);
            } catch (error) {
                showStatus(error.message, true);
            }
        }

        async function approve() {
            approvalModal.classList.add("show");
            approvalModal.setAttribute("aria-hidden", "false");
            approvalModal.querySelector("#mapping-confirm-approve").focus();
        }

        function closeApprovalModal() {
            approvalModal.classList.remove("show");
            approvalModal.setAttribute("aria-hidden", "true");
        }

        async function confirmApproval() {
            const decisions = captureDecisions();
            closeApprovalModal();
            showStatus("Validating and saving all decisions atomically…");
            try {
                await request(`/api/admin/lesson-rule-mapping/lessons/${current.lesson.id}/approve`, {
                    method: "POST",
                    body: JSON.stringify({ snapshot_token: current.snapshotToken, decisions }),
                });
                const lessonId = current.lesson.id;
                current = null;
                detail.innerHTML = "<p>Approved mapping saved.</p>";
                showStatus("All step decisions and rule links were saved.");
                await loadLessons(lessonId);
                await chooseLesson(lessonId);
            } catch (error) {
                showStatus(error.message, true);
            }
        }

        approvalModal.querySelectorAll("[data-mapping-modal-close]").forEach((button) => {
            button.addEventListener("click", closeApprovalModal);
        });
        approvalModal.addEventListener("click", (event) => {
            if (event.target === approvalModal) closeApprovalModal();
        });
        approvalModal.querySelector("#mapping-confirm-approve").addEventListener("click", confirmApproval);
        approvalModal.addEventListener("keydown", (event) => {
            if (event.key === "Escape" && approvalModal.classList.contains("show")) closeApprovalModal();
        });

        list.addEventListener("click", (event) => {
            const button = event.target.closest("[data-lesson-id]");
            if (button) void chooseLesson(button.dataset.lessonId);
        });

        toggleLessons.addEventListener("click", () => {
            const collapsed = layout.classList.toggle("lessons-collapsed");
            toggleLessons.setAttribute("aria-expanded", String(!collapsed));
            toggleLessons.setAttribute("aria-label", collapsed ? "Expand lesson list" : "Collapse lesson list");
            toggleLessons.title = collapsed ? "Expand lesson list" : "Collapse lesson list";
        });

        loadLessons().catch((error) => showStatus(error.message, true));
    }

    document.addEventListener("DOMContentLoaded", () => init());
    document.body.addEventListener("htmx:afterSwap", (event) => init(event.target));
})();
