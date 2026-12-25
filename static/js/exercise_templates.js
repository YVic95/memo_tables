(() => {
    const kinds = [
        ["table", "Table"], ["wordTransformation", "Word transformation"],
        ["sentenceTransformation", "Sentence transformation"], ["variantSelection", "Variant selection"],
        ["translationChoice", "Translation choice"], ["translationSpelling", "Translation spelling"],
        ["translationMatch", "Translation match"], ["sentenceGapChoice", "Sentence gap choice"],
        ["sentenceGapLetters", "Sentence gap letters"], ["correctError", "Correct the error"],
    ];
    const extensions = { "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp" };
    const fallbackWordTypes = [
        ["adjective", "Adjective"], ["adverb", "Adverb"], ["article", "Article"],
        ["conjunction", "Conjunction"], ["determiner", "Determiner"], ["interjection", "Interjection"],
        ["noun", "Noun"], ["numeral", "Numeral"], ["preposition", "Preposition"],
        ["pronoun", "Pronoun"], ["verb", "Verb"],
    ];
    const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
    const labelFor = (kind) => kinds.find(([value]) => value === kind)?.[1] || kind;
    const mixedLabelFor = (blueprint) => {
        const slotKinds = blueprint?.example?.table?.kinds;
        if (!Array.isArray(slotKinds) || slotKinds.length < 2) return null;
        return `Mixed (${slotKinds.join(" + ")})`;
    };
    const clone = (value) => JSON.parse(JSON.stringify(value));

    const request = async (url, options = {}) => {
        const headers = { ...(options.headers || {}) };
        if (!(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
        const response = await fetch(url, { ...options, headers });
        const raw = await response.text();
        let body;
        try { body = raw ? JSON.parse(raw) : {}; }
        catch { body = { detail: raw || `Request failed (${response.status})` }; }
        if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
        return body;
    };

    function init(root = document) {
        const app = root.querySelector("#exercise-templates-app");
        if (!app || app.dataset.initialized) return;
        app.dataset.initialized = "true";
        const status = app.querySelector("#exercise-template-status");
        const lessonList = app.querySelector("#exercise-lesson-list");
        const detail = app.querySelector("#exercise-rule-detail");
        let lessonData = { language_pairs: [], unassigned_rules: [], word_types: [] };
        let selectedRule = null;
        let savedVersion = null;
        let savedDocument = null;
        let planObjective = "";
        let planMessage = "";
        let planRequest = "";
        let planCandidates = [];
        let planExcluded = [];
        let planWarnings = [];
        const drafts = new Map();
        const improvementRequests = new Map();
        const overrideReasons = new Map();
        const overridePriorities = new Map();
        const pendingImageIds = new Set();
        const assistantMessages = new Map();
        const generationNotes = new Map();
        const expandedLessons = new Set();
        const cardOpenState = new Map();
        const openWordTypePickers = new Set();

        const showStatus = (message, error = false) => {
            status.textContent = message;
            status.classList.toggle("error-message", error);
        };
        const setPageLoader = (active) => document.getElementById("loader")?.classList.toggle("htmx-request", active);
        const priorityBadge = (priority) => `<span class="exercise-priority priority-${esc(priority)}">${esc(priority)}</span>`;
        const assetUrl = (kind, image) => `/api/admin/exercise-templates/images/${selectedRule.id}/${encodeURIComponent(kind)}/${image.id}.${extensions[image.content_type] || "webp"}`;
        const wordTypeOptions = () => {
            const options = (lessonData.word_types || []).map((item) => ({ slug: item.slug, name: item.name }));
            const seen = new Set(options.map((item) => item.slug));
            for (const [slug, name] of fallbackWordTypes) if (!seen.has(slug)) options.push({ slug, name });
            return options;
        };
        const wordTypeName = (slug) => wordTypeOptions().find((item) => item.slug === slug)?.name || slug;
        const wordSubtypeGroups = {
            verb: [["regular", "Regular"], ["stem_e_ie", "e→ie stem-changing"], ["stem_o_ue", "o→ue stem-changing"], ["stem_e_i", "e→i stem-changing"], ["irregular_yo", "Irregular yo"], ["double_irregular", "Double irregularity"], ["irregular_future", "Irregular future stem"], ["irregular_preterite", "Irregular preterite stem"], ["irregular_participle", "Irregular participle"], ["suppletive", "Suppletive (ser/ir)"], ["defective", "Defective"]],
            noun: [["regular", "Regular"], ["gender_exception", "Gender exception"], ["meaning_by_gender", "Meaning by gender"], ["plural_es", "Plural in -es"], ["plural_invariable", "Invariable plural"], ["uncountable", "Uncountable"], ["compound", "Compound"]],
            adjective: [["regular", "Regular"], ["invariable_gender", "Invariable gender"], ["apocopated", "Apocopated (short form)"], ["irregular_comparative", "Irregular comparative"]],
            adverb: [["mente_derived", "-mente derived"], ["irregular_suppletive", "Irregular (bien/mal)"], ["time", "Time"], ["place", "Place"], ["frequency", "Frequency"], ["manner", "Manner"], ["degree", "Degree/quantity"]],
        };
        const wordSubtypeLabel = (slug) => Object.values(wordSubtypeGroups).flat().find(([value]) => value === slug)?.[1] || slug;
        const allowedSubtypesForTypes = (types) => {
            const list = (types && types.length ? types : Object.keys(wordSubtypeGroups))
                .flatMap((type) => wordSubtypeGroups[type] || []);
            return [...new Map(list.map(([slug, name]) => [slug, name])).entries()].map(([slug, name]) => ({ slug, name }));
        };
        const renderWordTypePicker = (kind, selected = []) => {
            const selectedSet = new Set(selected || []);
            const summary = selectedSet.size ? [...selectedSet].map(wordTypeName).join(", ") : "None";
            return `<details class="exercise-word-types-picker" data-word-type-picker="${esc(kind)}"${openWordTypePickers.has(kind) ? " open" : ""} title="Word types decide which future word or sentence exercises this template should be shown for."><summary><span class="exercise-word-types-label">Word types:</span> <strong>${esc(summary)}</strong></summary><div class="exercise-word-type-options">${wordTypeOptions().map(({ slug, name }) => `<label><input type="checkbox" data-word-type-kind="${esc(kind)}" value="${esc(slug)}" ${selectedSet.has(slug) ? "checked" : ""}> ${esc(name)}</label>`).join("")}</div></details>`;
        };

        const openWordSubtypePickers = new Set();
        const renderWordSubtypePicker = (kind, selected = [], selectedTypes = []) => {
            const selectedSet = new Set(selected || []);
            const summary = selectedSet.size ? [...selectedSet].map(wordSubtypeLabel).join(", ") : "Any (generic)";
            const options = allowedSubtypesForTypes(selectedTypes);
            const optionsHtml = options.length
                ? options.map(({ slug, name }) => `<label><input type="checkbox" data-word-subtype-kind="${esc(kind)}" value="${esc(slug)}" ${selectedSet.has(slug) ? "checked" : ""}> ${esc(name)}</label>`).join("")
                : `<span class="exercise-word-type-options-hint">No subtypes for the selected word types — subtypes apply to noun, verb, adjective and adverb.</span>`;
            return `<details class="exercise-word-types-picker" data-word-subtype-picker="${esc(kind)}"${openWordSubtypePickers.has(kind) ? " open" : ""} title="Word subtypes narrow this template to words with a specific pattern (e.g. o→ue stem-changing verbs). Empty means any word of the selected types."><summary><span class="exercise-word-types-label">Subtypes:</span> <strong>${esc(summary)}</strong></summary><div class="exercise-word-type-options">${optionsHtml}</div></details>`;
        };

        const ruleMatchesFilters = (rule, ignoreSearch = false) => {
            const search = app.querySelector("#exercise-lesson-search").value.trim().toLowerCase();
            const kind = app.querySelector("#exercise-type-filter").value;
            const priority = app.querySelector("#exercise-priority-filter").value;
            const statusFilter = app.querySelector("#exercise-template-status-filter").value;
            const text = `${rule.name} ${rule.canonical_name} ${rule.category} ${Object.values(rule.mixed_labels || {}).join(" ")}`.toLowerCase();
            const kindMatches = kind === "all" || Object.hasOwn(rule.priorities || {}, kind);
            const priorityMatches = priority === "all" || Object.values(rule.priorities || {}).includes(priority);
            const statusMatches = statusFilter === "all" || (statusFilter === "saved") === rule.has_template;
            return (ignoreSearch || !search || text.includes(search)) && kindMatches && priorityMatches && statusMatches;
        };
        const renderRuleButton = (rule) => {
            const badges = Object.entries(rule.priorities || {}).map(([kind, priority]) =>
                `<span class="exercise-rule-kind-badge" title="${esc((rule.mixed_labels || {})[kind] || labelFor(kind))}">${esc((rule.mixed_labels || {})[kind] || labelFor(kind))} · ${priorityBadge(priority)}</span>`
            ).join("");
            return `<button type="button" class="exercise-rule-option ${selectedRule?.id === rule.id ? "selected" : ""}" data-rule-id="${esc(rule.id)}">
                <strong>${esc(rule.name)}</strong><small>${esc(rule.category)} · ${rule.has_template ? `Template v${esc(rule.version)}` : "No approved template"}</small>
                <span class="exercise-rule-priority-list">${badges || "No approved exercise types yet"}</span>
            </button>`;
        };
        const renderLessonList = () => {
            const search = app.querySelector("#exercise-lesson-search").value.trim().toLowerCase();
            const pairGroups = lessonData.language_pairs.map((pair) => {
                const lessonsHtml = pair.lessons.map((lesson) => {
                    const lessonMatches = !search || lesson.name.toLowerCase().includes(search);
                    const rules = lesson.rules.filter((rule) => ruleMatchesFilters(rule, lessonMatches));
                    if (!lessonMatches && !rules.length) return "";
                    const open = expandedLessons.has(lesson.id) || (!!search && rules.length > 0);
                    const ruleHtml = rules.length
                        ? rules.map(renderRuleButton).join("")
                        : `<p class="exercise-no-lesson-rules">${lesson.rules.length ? "No rules match these filters." : "No grammar rules are linked to this lesson."}</p>`;
                    return `<article class="exercise-lesson-entry">
                        <button type="button" class="exercise-lesson-toggle" data-toggle-lesson="${esc(lesson.id)}" aria-expanded="${open}">
                            <span class="exercise-lesson-order">${esc(lesson.lesson_order)}</span><strong>${esc(lesson.name)}</strong>
                            <i class="fa-solid ${open ? "fa-chevron-down" : "fa-chevron-right"}" aria-hidden="true"></i>
                        </button><div class="exercise-lesson-rules" ${open ? "" : "hidden"}>${ruleHtml}</div>
                    </article>`;
                }).join("");
                return lessonsHtml ? `<section class="exercise-language-group"><h3>${esc(pair.native_language)} → ${esc(pair.target_language)}</h3>${lessonsHtml}</section>` : "";
            }).join("");
            const unassigned = lessonData.unassigned_rules.filter(ruleMatchesFilters);
            const unassignedHtml = unassigned.length ? `<section class="exercise-unassigned-group">
                <h3>Rules not linked to a lesson <span>${unassigned.length}</span></h3>
                <p>These rules have no lesson-step association yet.</p>${unassigned.map(renderRuleButton).join("")}
            </section>` : "";
            lessonList.innerHTML = `${pairGroups}${unassignedHtml}` || "<p>No lessons found.</p>";
        };

        const annotationTitle = (annotations, pointer) => {
            const found = (annotations || []).find((a) => a.json_pointer === pointer);
            return found ? ` title="${esc(found.rationale)}" data-rationale="${esc(found.rationale)}"` : "";
        };
        const annotationLabel = (pointer, example) => {
            const parts = pointer.split("/").slice(1);
            const index = Number(parts[parts.length - 1]);
            if (parts[0] === "table" && parts[1] === "cells") {
                const cell = example.table?.cells?.[Number(parts[2])];
                const row = example.table?.rows?.find((x) => x.id === cell?.rowId)?.label;
                const col = example.table?.columns?.find((x) => x.id === cell?.columnId)?.label;
                const field = parts[3] === "value" ? "target form" : parts[3] === "sentence" ? "sentence context" : parts[3] || "cell";
                return `Table cell${row || col ? ` · ${[row, col].filter(Boolean).join(" × ")}` : ` ${Number(parts[2]) + 1}`} · ${field}`;
            }
            if (parts[0] === "table" && parts[1] === "sentences") {
                return `Shared sentence ${Number(parts[2]) + 1}${parts.length > 3 ? ` · segment ${Number(parts[3]) + 1}` : ""}`;
            }
            if (parts[0] === "table" && ["rows", "columns"].includes(parts[1])) {
                const value = example.table?.[parts[1]]?.[Number(parts[2])]?.label;
                return `${parts[1] === "rows" ? "Table row" : "Table column"} · ${value || Number(parts[2]) + 1}`;
            }
            if (parts.includes("segments")) {
                const segmentIndex = Number(parts[parts.indexOf("segments") + 1]);
                return `Sentence segment ${segmentIndex + 1}${parts.at(-1) === "text" ? " · word" : ""}`;
            }
            if (parts.includes("options")) return `Answer choice ${index + 1}`;
            if (parts.includes("correctOptionId")) return "Correct answer";
            if (parts.includes("answer")) return "Spelling answer";
            return "Exercise example detail";
        };

        const renderSegments = (segments, annotations, basePointer) => (segments || []).map((segment, i) => {
            const pointer = `${basePointer}/${i}`;
            return segment.kind === "blank"
                ? `<span class="exercise-preview-blank"${annotationTitle(annotations, pointer)}>________</span>`
                : `<span class="exercise-preview-word"${annotationTitle(annotations, pointer)}>${esc(segment.text || "")}${segment.translation ? `<small>${esc(segment.translation)}</small>` : ""}</span>`;
        }).join(" ");

        const renderTableHint = (blueprint, pointer) => {
            const hint = (blueprint.image_hints || []).find((item) => item.target_pointer === pointer);
            if (!hint) return "";
            const image = (blueprint.image_assets || []).find((item) => item.target_pointer === pointer);
            if (image) return `<div class="exercise-image-hint uploaded"><img src="${esc(assetUrl(blueprint.kind, image))}" alt="${esc(hint.alt_text)}"><details class="exercise-image-details"><summary>Image description & controls</summary><p class="exercise-image-prompt">${esc(hint.prompt)}</p><small>${esc(hint.alt_text)}</small><button type="button" data-copy-image-prompt="${esc(hint.prompt)}">Copy image prompt</button><label>Replace image <input type="file" accept="image/png,image/jpeg,image/webp" data-upload-image data-kind="${esc(blueprint.kind)}" data-target-pointer="${esc(pointer)}"></label><small>Uploads are resized and converted to WebP automatically.</small><button type="button" data-remove-image="${esc(image.id)}" data-kind="${esc(blueprint.kind)}">Remove image</button></details></div>`;
            return `<details class="exercise-image-hint missing"><summary>Suggested image (optional)</summary><p>${esc(hint.prompt)}</p><small>${esc(hint.alt_text)}</small><button type="button" data-copy-image-prompt="${esc(hint.prompt)}">Copy image prompt</button><label>Upload image <input type="file" accept="image/png,image/jpeg,image/webp" data-upload-image data-kind="${esc(blueprint.kind)}" data-target-pointer="${esc(pointer)}"></label><small>Uploads are resized and converted to WebP automatically. Until an image is uploaded, the text label is shown.</small><button type="button" data-remove-image-hint data-kind="${esc(blueprint.kind)}" data-target-pointer="${esc(pointer)}">Remove image hint</button></details>`;
        };
        const renderTableAxis = (blueprint, label, translation, pointer) => {
            const imageReady = (blueprint.image_assets || []).some((asset) => asset.target_pointer === pointer);
            return `${imageReady ? "" : `${esc(label)}<small>${esc(translation)}</small>`}${renderTableHint(blueprint, pointer)}`;
        };

        const renderExample = (blueprint) => {
            const ex = blueprint.example || {};
            const notes = blueprint.annotations || [];
            const kind = blueprint.kind;
            if (["table", "wordTransformation", "sentenceTransformation", "variantSelection"].includes(kind) && ex.table) {
                const table = ex.table, columns = table.columns || [], rows = table.rows || [];
                const header = `<tr><th></th>${columns.map((col, i) => `<th${annotationTitle(notes, `/table/columns/${i}`)}>${renderTableAxis(blueprint, col.label, col.translation, `/table/columns/${i}`)}</th>`).join("")}</tr>`;
                const nestedCells = Array.isArray(table.cells) && table.cells.length && Array.isArray(table.cells[0]);
                const body = rows.map((row, ri) => `<tr><th${annotationTitle(notes, `/table/rows/${ri}`)}>${renderTableAxis(blueprint, row.label, row.translation, `/table/rows/${ri}`)}</th>${columns.map((col, colCi) => {
                    const ci = nestedCells ? `${ri}/${colCi}` : (table.cells || []).findIndex((cell) => cell.rowId === row.id && cell.columnId === col.id);
                    const cell = nestedCells ? table.cells[ri]?.[colCi] : (table.cells || []).find((c) => c.rowId === row.id && c.columnId === col.id);
                    const rawBase = table.baseWords?.[cell?.baseWordIndex] ?? ex.baseWords?.[cell?.baseWordIndex];
                    const baseWord = typeof rawBase === "string" ? rawBase : rawBase?.text;
                    const variantCue = kind === "variantSelection" && baseWord
                        ? `<small class="exercise-preview-base-word">Context: ${esc(baseWord)}</small>`
                        : "";
                    const value = ["wordTransformation", "sentenceTransformation"].includes(kind) && baseWord
                        ? `<span class="word-transform-preview"><span class="base-word">${esc(baseWord)}</span><span class="transform-arrow" aria-label="transforms to">→</span><strong>${esc(cell?.value || "—")}</strong></span>`
                        : esc(cell?.value || "—");
                    const slotBaseWord = (slot) => {
                        const partBases = (slot.parts || []).map((part) => part.baseWord).filter(Boolean);
                        if (partBases.length) return partBases.join(" ");
                        const raw = table.baseWords?.[slot.baseWordIndex] ?? ex.baseWords?.[slot.baseWordIndex];
                        return typeof raw === "string" ? raw : raw?.text ?? "";
                    };
                    const nestedSlotsValue = (cell?.slots || []).map((slot) => {
                        const slotBase = slotBaseWord(slot);
                        const slotValue = slot.value ?? "";
                        return slotBase
                            ? `<span class="word-transform-preview"><span class="base-word">${esc(slotBase)}</span><span class="transform-arrow" aria-label="transforms to">→</span><strong>${esc(slotValue)}</strong></span>`
                            : esc(slotValue);
                    }).join(" | ");
                    const displayParts = nestedCells
                        ? (cell?.slots || []).flatMap((slot) => (slot.parts || []).map((part) => ({...part, _slotKind: slot.kind})))
                        : (cell?.parts || []);
                    const partsHtml = displayParts.length
                        ? `<div class="exercise-preview-parts">${displayParts.map((part) => `<span><small>${esc(part._slotKind ? `${part._slotKind} · ` : "")}${esc(part.role || "part")} · ${esc(part.mode || "")}</small> ${esc(part.value || "—")}${Array.isArray(part.options) && part.options.length ? `<small>(${part.options.map((option) => esc(option)).join(" / ")})</small>` : ""}</span>`).join("")}</div>`
                        : "";
                    const nestedValue = nestedCells && Array.isArray(cell?.value) ? (["wordTransformation", "sentenceTransformation"].includes(kind) && (cell?.slots || []).length ? nestedSlotsValue : esc(cell.value.join(" | "))) : value;
                    const seenSentences = new Set();
                    const sentencesHtml = nestedCells
                        ? (cell?.slots || []).map((slot, si) => {
                            const sidx = Number.isInteger(slot.sentenceIndex) ? slot.sentenceIndex : null;
                            const sent = slot.sentence || (sidx !== null ? table.sentences?.[sidx] : null) || cell?.sentence;
                            if (!sent || !sent.length) return "";
                            const key = sidx !== null ? `idx:${sidx}` : JSON.stringify(sent);
                            if (seenSentences.has(key)) return "";
                            seenSentences.add(key);
                            const basePtr = sidx !== null ? `/table/sentences/${sidx}` : `/table/cells/${ri}/${colCi}/slots/${si}/sentence`;
                            const label = sidx !== null ? `sentence ${sidx + 1}` : (slot.kind || "");
                            return `<div class="exercise-preview-sentence"><small>${esc(label)}</small> ${renderSegments(sent, notes, basePtr)}</div>`;
                        }).join("")
                        : (cell?.sentence ? `<div class="exercise-preview-sentence">${renderSegments(cell.sentence, notes, `/table/cells/${ci}/sentence`)}</div>` : "");
                    return `<td${annotationTitle(notes, `/table/cells/${ci}`)}>${nestedCells ? nestedValue : value}${variantCue}${partsHtml}${cell?.translation ? `<small>${esc(cell.translation)}</small>` : ""}${sentencesHtml}</td>`;
                }).join("")}</tr>`).join("");
                return `<div class="exercise-preview-scroll"><table class="exercise-preview-table">${header}${body}</table></div>`;
            }
            if (kind === "translationMatch" && ex.pairs) {
                return `<div class="exercise-preview-pairs">${ex.pairs.map((pair, i) => `<div${annotationTitle(notes, `/pairs/${i}`)}><span>${esc(pair.word)}</span><span>${esc(pair.translation)}</span></div>`).join("")}</div>`;
            }
            const items = ex.items || [];
            if (items.length) return items.map((item, index) => {
                const base = `/items/${index}`;
                const prompt = item.prompt || {};
                let promptHtml = "";
                if (prompt.kind === "translation") promptHtml = `<strong${annotationTitle(notes, `${base}/prompt`)}>${esc(prompt.text)}</strong>`;
                else if (prompt.kind === "sentence") promptHtml = `<div class="exercise-preview-sentence">${renderSegments(prompt.segments, notes, `${base}/prompt/segments`)}</div>`;
                else if (prompt.kind === "sentenceChoice") promptHtml = (prompt.options || []).map((option, oi) => {
                    const op = `${base}/prompt/options/${oi}`;
                    const contents = option.segments ? renderSegments(option.segments, notes, `${op}/segments`) : esc(option.text);
                    return `<div class="exercise-preview-option"${annotationTitle(notes, op)}><span class="exercise-preview-option-tag">${esc(option.id)}</span>${contents}</div>`;
                }).join("");
                const response = item.response || {};
                const choices = response.options ? `<div class="exercise-preview-choices">${response.options.map((option, oi) => `<div${annotationTitle(notes, `${base}/response/options/${oi}`)}><b>${esc(option.id)}</b> ${esc(option.text)}${option.translation ? `<small>${esc(option.translation)}</small>` : ""}</div>`).join("")}</div>` : response.answer ? `<div class="exercise-preview-answer"${annotationTitle(notes, `${base}/response`)}>Answer: ${esc(response.answer)}</div>` : "";
                let answer = response.answer || "";
                const correctId = response.correctOptionId;
                if (correctId) {
                    const correct = response.options?.find((option) => option.id === correctId) || prompt.options?.find((option) => option.id === correctId);
                    answer = correct ? (correct.text || (correct.segments || []).map((s) => s.text || "___").join(" ")) : correctId;
                }
                const answerPanel = answer ? `<p class="exercise-preview-answer-key"><strong>Answer key (admin preview):</strong> ${esc(answer)}</p>` : "";
                return `<article class="exercise-preview-item"><div class="exercise-preview-prompt">${promptHtml}</div>${choices}${answerPanel}</article>`;
            }).join("");
            return `<pre class="exercise-example-fallback">${esc(JSON.stringify(ex, null, 2))}</pre>`;
        };

        const renderJsonNode = (value, key = "", rootNode = false) => {
            const keyHtml = key === "" ? "" : `<span class="json-key">${esc(JSON.stringify(key))}</span><span class="json-punctuation">: </span>`;
            if (Array.isArray(value) || (value && typeof value === "object")) {
                const entries = Array.isArray(value) ? value.map((item, index) => [String(index), item]) : Object.entries(value);
                const typeLabel = Array.isArray(value) ? `Array · ${entries.length}` : `Object · ${entries.length}`;
                return `<details class="json-tree-node" ${rootNode ? "open" : ""}><summary>${keyHtml}<span class="json-structure">${typeLabel}</span></summary><div class="json-tree-children">${entries.map(([childKey, child]) => renderJsonNode(child, childKey)).join("") || `<span class="json-muted">${Array.isArray(value) ? "[]" : "{}"}</span>`}</div></details>`;
            }
            let valueHtml;
            if (typeof value === "string") valueHtml = `<span class="json-string">${esc(JSON.stringify(value))}</span>`;
            else if (typeof value === "number") valueHtml = `<span class="json-number">${value}</span>`;
            else if (typeof value === "boolean") valueHtml = `<span class="json-boolean">${value}</span>`;
            else valueHtml = `<span class="json-null">null</span>`;
            return `<div class="json-tree-line">${keyHtml}${valueHtml}</div>`;
        };

        const renderAnnotations = (blueprint) => (blueprint.annotations || []).length
            ? `<details class="exercise-annotations"><summary>Why these example elements? ${(blueprint.annotations || []).length} notes</summary>${blueprint.annotations.map((annotation) => `<div class="exercise-annotation"><strong>${esc(annotationLabel(annotation.json_pointer, blueprint.example))}</strong><p>${esc(annotation.rationale)}</p></div>`).join("")}</details>`
            : "";

        const getBlueprintForKind = (kind) => drafts.get(kind)
            || savedDocument?.exercise_blueprints?.find((item) => item.kind === kind)
            || null;
        const getCandidateForKind = (kind) => planCandidates.find((item) => item.kind === kind)
            || (getBlueprintForKind(kind) ? {
                kind,
                priority: getBlueprintForKind(kind).priority,
                word_types: getBlueprintForKind(kind).word_types || [],
                word_subtypes: getBlueprintForKind(kind).word_subtypes || [],
                rationale: getBlueprintForKind(kind).rationale,
                blueprint: getBlueprintForKind(kind).blueprint,
                sources: getBlueprintForKind(kind).sources || [],
            } : null);

        const renderBlueprintCard = (kind, candidate, isSaved) => {
            const blueprint = getBlueprintForKind(kind);
            const display = blueprint || candidate;
            if (!display) return "";
            const hasDraft = drafts.has(kind);
            const promptValue = improvementRequests.get(kind) || "";
            // Saved cards start collapsed to keep the rule page compact; proposals start open.
            const isCollapsed = cardOpenState.has(kind) ? !cardOpenState.get(kind) : Boolean(isSaved);
            return `<article class="exercise-blueprint-card${isCollapsed ? " collapsed" : ""}" data-blueprint-card="${esc(kind)}">
                <header class="exercise-blueprint-header"><div><button type="button" class="exercise-card-toggle" data-toggle-card="${esc(kind)}" aria-expanded="${!isCollapsed}"><i class="fa-solid ${isCollapsed ? "fa-chevron-right" : "fa-chevron-down"}" aria-hidden="true"></i><h3>${esc(mixedLabelFor(display) || labelFor(kind))}</h3></button><span class="${isSaved && !hasDraft ? "exercise-saved-label" : "exercise-proposed-label"}">${isSaved && !hasDraft ? "Approved template" : isSaved ? "Unapproved revision" : hasDraft ? "Generated proposal" : "Type proposal · no JSON yet"}</span></div>
                    <label class="exercise-priority-control">Priority<select data-priority-kind="${esc(kind)}"><option value="high" ${display.priority === "high" ? "selected" : ""}>High</option><option value="medium" ${display.priority === "medium" ? "selected" : ""}>Medium</option><option value="low" ${display.priority === "low" ? "selected" : ""}>Low</option></select></label>
                    ${renderWordTypePicker(kind, display.word_types || [])}
                    ${renderWordSubtypePicker(kind, display.word_subtypes || [], display.word_types || [])}
                    ${isSaved ? `<button type="button" class="exercise-delete-button" data-delete-saved="${esc(kind)}">Delete</button>` : `<button type="button" class="exercise-delete-button" data-remove-proposal="${esc(kind)}">Remove proposal</button>`}
                </header>
                <div class="exercise-blueprint-body"${isCollapsed ? " hidden" : ""}>
                    <p class="exercise-blueprint-rationale"><strong>Why this type:</strong> ${esc(display.rationale)}</p>
                    <p>${esc(display.blueprint)}</p>
                    <p class="exercise-source-list"><strong>Sources:</strong> ${esc((display.sources || []).join(" · ") || "None listed")}</p>
                    ${blueprint ? `<div class="exercise-preview-shell"><div class="exercise-preview-caption">Illustrative exercise preview</div>${renderExample(blueprint)}</div>${renderAnnotations(blueprint)}
                        <details class="exercise-json-inspector"><summary>Inspect this exercise JSON</summary><div class="json-tree">${renderJsonNode(blueprint, "", true)}</div></details>` : `<div class="exercise-plan-only">No exercise JSON yet. Generate this item to see its example and check for ambiguity.</div>`}
                    <label class="exercise-improvement-label" for="exercise-improvement-${esc(kind)}">Ask AI to generate or improve only this exercise</label>
                    <textarea id="exercise-improvement-${esc(kind)}" class="exercise-improvement-input" data-improvement-input="${esc(kind)}" placeholder="For example: make the noun number unambiguous; use a different example; remove image hints and use text instead…">${esc(promptValue)}</textarea>
                    <div class="exercise-blueprint-actions">
                        <button type="button" data-generate-blueprint="${esc(kind)}">${blueprint ? "Ask AI to improve" : generationNotes.has(kind) ? "Try generation again" : "Generate this exercise JSON"}</button>
                        ${blueprint ? `<button type="button" data-save-blueprint="${esc(kind)}">${isSaved && !hasDraft ? "Save priority/changes" : "Approve and save this exercise"}</button>` : ""}
                        ${blueprint ? `<button type="button" data-copy-blueprint-json="${esc(kind)}">Copy JSON</button>` : ""}
                    </div>
                    ${assistantMessages.get(kind) ? `<p class="exercise-agent-message" role="status">${esc(assistantMessages.get(kind))}</p>` : ""}
                    ${generationNotes.get(kind) ? `<p class="exercise-generation-note" role="status">${esc(generationNotes.get(kind))}</p>` : ""}
                </div>
            </article>`;
        };

        const renderExcludedCard = (item) => {
            const reason = overrideReasons.get(item.kind) || "";
            const priority = overridePriorities.get(item.kind) || "medium";
            return `<article class="exercise-excluded-card">
                <header><div><h4>${esc(labelFor(item.kind))}</h4><span>Not recommended for this rule</span></div>
                    <label class="exercise-priority-control">Priority<select data-override-priority="${esc(item.kind)}"><option value="high" ${priority === "high" ? "selected" : ""}>High</option><option value="medium" ${priority === "medium" ? "selected" : ""}>Medium</option><option value="low" ${priority === "low" ? "selected" : ""}>Low</option></select></label>
                    ${renderWordTypePicker(item.kind, item.word_types || [])}
                    ${renderWordSubtypePicker(item.kind, item.word_subtypes || [], item.word_types || [])}
                </header>
                <p>${esc(item.rationale)}</p>
                <label class="exercise-improvement-label" for="exercise-override-${esc(item.kind)}">Why do you still want this exercise type?</label>
                <textarea id="exercise-override-${esc(item.kind)}" class="exercise-improvement-input" data-override-reason="${esc(item.kind)}" placeholder="Explain what learning need this exercise should address…">${esc(reason)}</textarea>
                <button type="button" class="exercise-force-generate" data-force-generate="${esc(item.kind)}" ${reason.trim() ? "" : "disabled"}>Generate anyway</button>
            </article>`;
        };

        const renderDetail = () => {
            if (!selectedRule) return;
            const rule = selectedRule;
            const linkedLessons = [...new Set((rule.linked_lesson_steps || []).map((item) => `${item.lesson_order}. ${item.lesson}`))];
            const sourceContext = (rule.linked_lesson_steps || []).map((item) => `
                <article class="exercise-source-step"><h4>Lesson ${esc(item.lesson_order)} · ${esc(item.lesson)} — Step ${esc(item.step_number)}: ${esc(item.title)}</h4>
                    ${item.description ? `<p>${esc(item.description)}</p>` : ""}
                    ${item.scenario_excerpt ? `<pre>${esc(item.scenario_excerpt)}</pre>${item.scenario_excerpt_truncated ? "<small>Excerpt truncated for context.</small>" : ""}` : `<p class="exercise-source-unavailable">Scenario excerpt unavailable (${esc(item.scenario_excerpt_status)}).</p>`}
                </article>`).join("");
            const savedBlueprints = (savedDocument?.exercise_blueprints || []).map((blueprint) =>
                renderBlueprintCard(blueprint.kind, null, true)
            ).join("");
            const approvedCount = savedDocument?.exercise_blueprints?.length || 0;
            const planHtml = planCandidates.length
                ? planCandidates.map((candidate) => renderBlueprintCard(candidate.kind, candidate, false)).join("")
                : "";
            const excludedHtml = planExcluded.length
                ? `<div class="exercise-excluded-list"><h4>Not recommended for this rule</h4><p>These types are shown in gray with the planner's reason. To override it, explain why the exercise is still needed; the Generate anyway button stays inactive until you do.</p>${planExcluded.map(renderExcludedCard).join("")}</div>`
                : "";
            const overlapWarningsHtml = planWarnings.length
                ? `<div class="exercise-plan-warning" role="note"><strong>Possible repeated practice — review before generating:</strong><ul>${planWarnings.map((warning) => `<li>${esc(warning)}</li>`).join("")}</ul></div>`
                : "";
            const noPlan = !planCandidates.length && !planExcluded.length
                ? planObjective ? "<p>No unapproved exercise types were proposed. You can ask AI to re-plan.</p>" : "<p>First generate a type plan. It will list exercise types and rationales only—no example JSON yet.</p>"
                : "";
            detail.innerHTML = `
                <div class="exercise-rule-detail-heading"><div><p class="exercise-language-pair">${esc(rule.language_pair.native_language)} → ${esc(rule.language_pair.target_language)} · ${esc(rule.word_category || "")}</p><h2>${esc(rule.name)}</h2><p>${esc(rule.description || rule.canonical_description || "")}</p>${linkedLessons.length ? `<p class="exercise-rule-linked-lessons"><strong>Also linked under:</strong> ${linkedLessons.map(esc).join(" · ")}</p>` : ""}</div>
                    <button type="button" id="exercise-template-plan">${planObjective ? "Re-plan exercise types" : "Plan exercise types"}</button></div>
                <p class="exercise-ai-context-note">AI planning and per-exercise requests include all ${approvedCount} approved template${approvedCount === 1 ? "" : "s"} for this rule, approved templates for other rules linked to the same lessons, and the linked lesson sections. Unapproved proposals are not shared.</p>
                ${sourceContext ? `<details class="exercise-template-source-context"><summary>Lesson context supplied to the agent (${(rule.linked_lesson_steps || []).length} linked steps)</summary>${sourceContext}</details>` : "<p>This rule is not linked to any lesson steps, so no scenario sections are available.</p>"}
                ${savedBlueprints ? `<section><h3>Approved exercise templates</h3>${savedBlueprints}</section>` : ""}
                <section class="exercise-type-plan"><h3>Proposed exercise types</h3>
                    <label class="exercise-improvement-label" for="exercise-plan-request">Planning feedback (optional)</label>
                    <textarea id="exercise-plan-request" class="exercise-improvement-input" maxlength="4000" placeholder="For example: avoid repeating an approved exercise; use only examples from Step 2; remove a type that cannot be made clear…">${esc(planRequest)}</textarea>
                    <p class="exercise-priority-help">This note is sent when you plan or re-plan. The agent still checks the rule and lesson excerpts.</p>
                    ${planObjective ? `<p class="exercise-plan-objective"><strong>Learning objective:</strong> ${esc(planObjective)}</p>` : ""}${planMessage ? `<p class="exercise-agent-message">${esc(planMessage)}</p>` : ""}${overlapWarningsHtml}${planHtml}${excludedHtml}${noPlan}</section>`;
        };

        const loadRule = async (id) => {
            showStatus("Loading rule and lesson context…");
            try {
                const data = await request(`/api/admin/exercise-templates/rules/${id}`);
                selectedRule = data.grammar_rule;
                savedVersion = data.saved?.version ?? null;
                savedDocument = data.saved?.template ? clone(data.saved.template) : null;
                planObjective = ""; planMessage = ""; planRequest = ""; planCandidates = []; planExcluded = []; planWarnings = [];
                drafts.clear(); improvementRequests.clear(); assistantMessages.clear(); generationNotes.clear();
                overrideReasons.clear(); overridePriorities.clear(); cardOpenState.clear(); openWordTypePickers.clear(); openWordSubtypePickers.clear();
                renderLessonList(); renderDetail(); showStatus("");
            } catch (error) { showStatus(error.message, true); }
        };

        const setBusy = (button, active, message) => {
            if (button) button.disabled = active;
            app.setAttribute("aria-busy", String(active));
            setPageLoader(active);
            showStatus(message);
        };
        const clearBusy = (button) => {
            if (button) button.disabled = false;
            app.removeAttribute("aria-busy");
            setPageLoader(false);
        };
        const imagePath = (kind, image) => `/api/admin/exercise-templates/rules/${selectedRule.id}/blueprints/${encodeURIComponent(kind)}/images/${image.id}.${extensions[image.content_type]}`;
        const removePendingImage = async (kind, image) => {
            if (!pendingImageIds.has(image.id)) return;
            await request(imagePath(kind, image), { method: "DELETE" });
            pendingImageIds.delete(image.id);
        };

        const uploadImage = async (kind, pointer, file) => {
            const form = new FormData();
            form.append("file", file);
            form.append("target_pointer", pointer);
            return request(`/api/admin/exercise-templates/rules/${selectedRule.id}/blueprints/${encodeURIComponent(kind)}/images`, {
                method: "POST", body: form,
            });
        };

        const renderPriorityChange = (kind, value) => {
            const candidate = planCandidates.find((item) => item.kind === kind);
            const blueprint = getBlueprintForKind(kind);
            if (candidate) candidate.priority = value;
            if (blueprint) {
                const edited = clone(blueprint);
                edited.priority = value;
                drafts.set(kind, edited);
            }
            renderDetail();
        };

        const pruneSubtypesForTypes = (subtypes, types) => {
            const allowed = new Set(allowedSubtypesForTypes(types).map((option) => option.slug));
            return (subtypes || []).filter((slug) => allowed.has(slug));
        };

        const renderWordTypesChange = (kind, values) => {
            const unique = [...new Set(values)];
            const candidate = planCandidates.find((item) => item.kind === kind);
            if (candidate) {
                candidate.word_types = [...unique];
                candidate.word_subtypes = pruneSubtypesForTypes(candidate.word_subtypes, unique);
            }
            const excluded = planExcluded.find((item) => item.kind === kind);
            if (excluded) {
                excluded.word_types = [...unique];
                excluded.word_subtypes = pruneSubtypesForTypes(excluded.word_subtypes, unique);
            }
            const blueprint = getBlueprintForKind(kind);
            if (blueprint) {
                const edited = clone(blueprint);
                edited.word_types = [...unique];
                edited.word_subtypes = pruneSubtypesForTypes(edited.word_subtypes, unique);
                drafts.set(kind, edited);
            }
            renderDetail();
        };

        const renderWordSubtypesChange = (kind, values) => {
            const unique = [...new Set(values)];
            const candidate = planCandidates.find((item) => item.kind === kind);
            if (candidate) candidate.word_subtypes = [...unique];
            const excluded = planExcluded.find((item) => item.kind === kind);
            if (excluded) excluded.word_subtypes = [...unique];
            const blueprint = getBlueprintForKind(kind);
            if (blueprint) {
                const edited = clone(blueprint);
                edited.word_subtypes = [...unique];
                drafts.set(kind, edited);
            }
            renderDetail();
        };

        const cleanupPendingBlueprintAssets = async (kind, blueprint) => {
            for (const asset of blueprint?.image_assets || []) {
                if (pendingImageIds.has(asset.id)) await removePendingImage(kind, asset);
            }
        };

        const runPlan = async (button) => {
            if (planCandidates.length && !window.confirm("Replace the current unapproved exercise-type proposals?")) return;
            setBusy(button, true, "Choosing exercise types and writing rationales…");
            try {
                for (const candidate of planCandidates) await cleanupPendingBlueprintAssets(candidate.kind, drafts.get(candidate.kind));
                const result = await request(`/api/admin/exercise-templates/rules/${selectedRule.id}/plan`, {
                    method: "POST",
                    body: JSON.stringify({
                        request: planRequest.trim() || "Plan useful exercise types for this rule; do not generate examples.",
                    }),
                });
                planObjective = result.learning_objective;
                planMessage = result.assistant_message;
                planCandidates = result.candidates || [];
                planExcluded = result.excluded || [];
                planWarnings = result.overlap_warnings || [];
                drafts.clear(); generationNotes.clear(); overrideReasons.clear(); overridePriorities.clear();
                renderDetail();
                showStatus("Exercise-type plan ready. Generate and approve each exercise separately.");
            } catch (error) { showStatus(error.message, true); }
            finally { clearBusy(button); }
        };

        const generateBlueprint = async (kind, button, override = null) => {
            const candidate = getCandidateForKind(kind);
            if (!candidate) return;
            const current = drafts.get(kind)
                || savedDocument?.exercise_blueprints?.find((item) => item.kind === kind)
                || null;
            const requestText = improvementRequests.get(kind) || "";
            setBusy(button, true, `${current ? "Improving" : "Generating"} ${labelFor(kind)} only…`);
            try {
                const result = await request(`/api/admin/exercise-templates/rules/${selectedRule.id}/blueprints/${encodeURIComponent(kind)}/generate`, {
                    method: "POST",
                    body: JSON.stringify({
                        candidate,
                        current_blueprint: current,
                        request: requestText || (current ? "Improve this one exercise for clarity, correctness, and unambiguous answers." : "Generate this one exercise using the selected design."),
                        force_generate: Boolean(override?.reason),
                        override_reason: override?.reason || null,
                    }),
                });
                if (result.can_generate === false) {
                    const reason = result.unavailable_reason || result.assistant_message || "No unambiguous example is available from the current lesson/rule context.";
                    generationNotes.set(kind, reason);
                    if (planCandidates.some((item) => item.kind === kind)) {
                        planMessage = [planMessage, `${labelFor(kind)} needs revision: ${reason}`].filter(Boolean).join("\n");
                    }
                    renderDetail();
                    showStatus(`${labelFor(kind)} remains in the proposal; review the reason and revise or remove it.`);
                    return;
                }
                const blueprint = result.blueprint;
                const previous = current;
                const previousAssets = previous?.image_assets || [];
                blueprint.image_assets = (blueprint.image_hints || []).flatMap((hint) => {
                    const priorHint = previous?.image_hints?.find((item) => item.target_pointer === hint.target_pointer);
                    if (priorHint?.prompt !== hint.prompt) return [];
                    return previousAssets.filter((asset) => asset.target_pointer === hint.target_pointer);
                });
                const retainedIds = new Set(blueprint.image_assets.map((asset) => asset.id));
                for (const asset of previousAssets) {
                    if (!retainedIds.has(asset.id) && pendingImageIds.has(asset.id)) await removePendingImage(kind, asset);
                }
                drafts.set(kind, blueprint);
                assistantMessages.set(kind, result.assistant_message);
                generationNotes.delete(kind);
                renderDetail();
                showStatus(`${labelFor(kind)} proposal ready. Review the example, images, annotations, and priority before saving.`);
            } catch (error) { showStatus(error.message, true); }
            finally { clearBusy(button); }
        };

        const saveBlueprint = async (kind, button) => {
            const blueprint = getBlueprintForKind(kind);
            if (!blueprint) return;
            const objective = savedDocument?.learning_objective || planObjective || `Practice ${selectedRule.name}.`;
            setBusy(button, true, `Saving ${labelFor(kind)} template…`);
            try {
                const result = await request(`/api/admin/exercise-templates/rules/${selectedRule.id}/blueprints/${encodeURIComponent(kind)}`, {
                    method: "PUT",
                    body: JSON.stringify({ expected_version: savedVersion, learning_objective: objective, blueprint }),
                });
                savedVersion = result.saved?.version ?? null;
                savedDocument = result.saved?.template ? clone(result.saved.template) : null;
                for (const asset of blueprint.image_assets || []) pendingImageIds.delete(asset.id);
                planCandidates = planCandidates.filter((candidate) => candidate.kind !== kind);
                drafts.delete(kind); improvementRequests.delete(kind); assistantMessages.delete(kind); generationNotes.delete(kind);
                renderDetail();
                await loadLessons();
                showStatus(`${labelFor(kind)} template approved and saved.`);
            } catch (error) { showStatus(error.message, true); }
            finally { clearBusy(button); }
        };

        const deleteSavedBlueprint = async (kind, button) => {
            if (!window.confirm(`Delete the saved ${labelFor(kind)} template from this rule?`)) return;
            setBusy(button, true, `Deleting ${labelFor(kind)} template…`);
            try {
                await cleanupPendingBlueprintAssets(kind, drafts.get(kind));
                const result = await request(`/api/admin/exercise-templates/rules/${selectedRule.id}/blueprints/${encodeURIComponent(kind)}?expected_version=${savedVersion}`, { method: "DELETE" });
                savedVersion = result.saved?.version ?? null;
                savedDocument = result.saved?.template ? clone(result.saved.template) : null;
                drafts.delete(kind);
                renderDetail(); await loadLessons();
                showStatus(`${labelFor(kind)} template deleted.`);
            } catch (error) { showStatus(error.message, true); }
            finally { clearBusy(button); }
        };

        const removeProposedKind = async (kind) => {
            const blueprint = drafts.get(kind);
            try { await cleanupPendingBlueprintAssets(kind, blueprint); }
            catch (error) { showStatus(`Could not clean up an uploaded image: ${error.message}`, true); return; }
            drafts.delete(kind);
            improvementRequests.delete(kind); assistantMessages.delete(kind); generationNotes.delete(kind);
            planCandidates = planCandidates.filter((candidate) => candidate.kind !== kind);
            renderDetail();
            showStatus(`${labelFor(kind)} removed from the unapproved proposal.`);
        };

        const removeImageReference = async (kind, pointer, imageId) => {
            const blueprint = getBlueprintForKind(kind);
            if (!blueprint) return;
            const edited = clone(blueprint);
            const pendingAtTarget = edited.image_assets.filter((asset) =>
                pendingImageIds.has(asset.id) && (pointer ? asset.target_pointer === pointer : asset.id === imageId)
            );
            for (const asset of pendingAtTarget) await removePendingImage(kind, asset);
            edited.image_assets = edited.image_assets.filter((asset) => pointer ? asset.target_pointer !== pointer : asset.id !== imageId);
            if (pointer) edited.image_hints = edited.image_hints.filter((hint) => hint.target_pointer !== pointer);
            drafts.set(kind, edited);
            renderDetail();
            showStatus(pointer ? "Image hint removed; the table will use its text label." : "Image removed. The table now shows its text label; upload a new image anytime.");
        };

        const renderLessons = async () => {
            try {
                lessonData = await request("/api/admin/exercise-templates/lessons");
                app.querySelector("#exercise-type-filter").innerHTML = `<option value="all">All types</option>${kinds.map(([value, label]) => `<option value="${esc(value)}">${esc(label)}</option>`).join("")}`;
                renderLessonList();
                const count = lessonData.language_pairs.reduce((total, pair) => total + pair.lessons.length, 0);
                showStatus(`${count} lessons loaded in saved order.`);
            } catch (error) { showStatus(error.message, true); }
        };

        app.addEventListener("click", async (event) => {
            const cardToggle = event.target.closest("[data-toggle-card]");
            if (cardToggle) {
                cardOpenState.set(cardToggle.dataset.toggleCard, cardToggle.getAttribute("aria-expanded") !== "true");
                renderDetail(); return;
            }
            const lessonToggle = event.target.closest("[data-toggle-lesson]");
            if (lessonToggle) {
                const id = lessonToggle.dataset.toggleLesson;
                if (expandedLessons.has(id)) expandedLessons.delete(id); else expandedLessons.add(id);
                renderLessonList(); return;
            }
            const ruleButton = event.target.closest("[data-rule-id]");
            if (ruleButton) { await loadRule(ruleButton.dataset.ruleId); return; }
            if (event.target.closest("#exercise-template-plan")) { await runPlan(event.target.closest("#exercise-template-plan")); return; }
            const generateButton = event.target.closest("[data-generate-blueprint]");
            if (generateButton) { await generateBlueprint(generateButton.dataset.generateBlueprint, generateButton); return; }
            const forceButton = event.target.closest("[data-force-generate]");
            if (forceButton) {
                const kind = forceButton.dataset.forceGenerate;
                const excluded = planExcluded.find((item) => item.kind === kind);
                const reason = overrideReasons.get(kind)?.trim();
                if (!excluded || !reason) return;
                const priority = overridePriorities.get(kind) || "medium";
                planCandidates.push({
                    kind,
                    priority,
                    word_types: [...(excluded.word_types || [])],
                    word_subtypes: [...(excluded.word_subtypes || [])],
                    rationale: excluded.rationale,
                    blueprint: `Admin override: create this exercise because ${reason}`,
                    sources: [],
                });
                planExcluded = planExcluded.filter((item) => item.kind !== kind);
                improvementRequests.set(kind, `Admin override justification: ${reason}`);
                renderDetail();
                const newButton = detail.querySelector(`[data-generate-blueprint="${CSS.escape(kind)}"]`);
                await generateBlueprint(kind, newButton, { reason });
                return;
            }
            const saveButton = event.target.closest("[data-save-blueprint]");
            if (saveButton) { await saveBlueprint(saveButton.dataset.saveBlueprint, saveButton); return; }
            const deleteButton = event.target.closest("[data-delete-saved]");
            if (deleteButton) { await deleteSavedBlueprint(deleteButton.dataset.deleteSaved, deleteButton); return; }
            const removeProposal = event.target.closest("[data-remove-proposal]");
            if (removeProposal) { await removeProposedKind(removeProposal.dataset.removeProposal); return; }
            const removeImage = event.target.closest("[data-remove-image]");
            if (removeImage) { await removeImageReference(removeImage.dataset.kind, null, removeImage.dataset.removeImage); return; }
            const removeHint = event.target.closest("[data-remove-image-hint]");
            if (removeHint) { await removeImageReference(removeHint.dataset.kind, removeHint.dataset.targetPointer, null); return; }
            const copyJson = event.target.closest("[data-copy-blueprint-json]");
            if (copyJson) {
                const blueprint = getBlueprintForKind(copyJson.dataset.copyBlueprintJson);
                if (!blueprint) { showStatus("No exercise JSON to copy yet.", true); return; }
                try {
                    await navigator.clipboard.writeText(JSON.stringify(blueprint, null, 2));
                    const previousText = copyJson.textContent;
                    copyJson.textContent = "Copied";
                    showStatus(`${labelFor(copyJson.dataset.copyBlueprintJson)} JSON copied.`);
                    window.setTimeout(() => { if (copyJson.isConnected) copyJson.textContent = previousText; }, 1400);
                } catch {
                    showStatus("Clipboard access failed. Open Inspect this exercise JSON and copy it manually.", true);
                }
                return;
            }
            const copyPrompt = event.target.closest("[data-copy-image-prompt]");
            if (copyPrompt) {
                try {
                    await navigator.clipboard.writeText(copyPrompt.dataset.copyImagePrompt || "");
                    const previousText = copyPrompt.textContent;
                    copyPrompt.textContent = "Copied";
                    showStatus("Image-generation prompt copied.");
                    window.setTimeout(() => { if (copyPrompt.isConnected) copyPrompt.textContent = previousText; }, 1400);
                } catch {
                    showStatus("Clipboard access failed. Select and copy the prompt text shown beside the image.", true);
                }
                return;
            }
        });

        app.addEventListener("toggle", (event) => {
            const subtypePicker = event.target?.closest?.("[data-word-subtype-picker]");
            if (subtypePicker) {
                if (subtypePicker.open) openWordSubtypePickers.add(subtypePicker.dataset.wordSubtypePicker);
                else openWordSubtypePickers.delete(subtypePicker.dataset.wordSubtypePicker);
                return;
            }
            const picker = event.target?.closest?.("[data-word-type-picker]");
            if (!picker) return;
            if (picker.open) openWordTypePickers.add(picker.dataset.wordTypePicker);
            else openWordTypePickers.delete(picker.dataset.wordTypePicker);
        }, true);

        app.addEventListener("change", async (event) => {
            const priority = event.target.closest("[data-priority-kind]");
            if (priority) { renderPriorityChange(priority.dataset.priorityKind, priority.value); return; }
            const overridePriority = event.target.closest("[data-override-priority]");
            if (overridePriority) { overridePriorities.set(overridePriority.dataset.overridePriority, overridePriority.value); return; }
            const wordSubtypeCheckbox = event.target.closest("[data-word-subtype-kind]");
            if (wordSubtypeCheckbox) {
                const kind = wordSubtypeCheckbox.dataset.wordSubtypeKind;
                const card = wordSubtypeCheckbox.closest("[data-blueprint-card], .exercise-excluded-card");
                const values = [...(card?.querySelectorAll("[data-word-subtype-kind]") || [])].filter((input) => input.checked).map((input) => input.value);
                openWordSubtypePickers.add(kind);
                renderWordSubtypesChange(kind, values);
                return;
            }
            const wordTypeCheckbox = event.target.closest("[data-word-type-kind]");
            if (wordTypeCheckbox) {
                const kind = wordTypeCheckbox.dataset.wordTypeKind;
                const card = wordTypeCheckbox.closest("[data-blueprint-card], .exercise-excluded-card");
                const values = [...(card?.querySelectorAll("[data-word-type-kind]") || [])].filter((input) => input.checked).map((input) => input.value);
                openWordTypePickers.add(kind);
                renderWordTypesChange(kind, values);
                return;
            }
            const uploadInput = event.target.closest("[data-upload-image]");
            if (uploadInput?.files?.[0]) {
                const kind = uploadInput.dataset.kind, pointer = uploadInput.dataset.targetPointer, file = uploadInput.files[0];
                setBusy(uploadInput, true, "Uploading private table hint image…");
                try {
                    const response = await uploadImage(kind, pointer, file);
                    const blueprint = clone(getBlueprintForKind(kind));
                    const previousAtPointer = blueprint.image_assets.find((image) => image.target_pointer === pointer);
                    if (previousAtPointer && pendingImageIds.has(previousAtPointer.id)) await removePendingImage(kind, previousAtPointer);
                    blueprint.image_assets = blueprint.image_assets.filter((image) => image.target_pointer !== pointer);
                    blueprint.image_assets.push(response.image);
                    pendingImageIds.add(response.image.id);
                    drafts.set(kind, blueprint);
                    renderDetail();
                    showStatus("Image uploaded privately. Save this individual template to keep it.");
                } catch (error) { showStatus(error.message, true); }
                finally { clearBusy(uploadInput); }
            }
        });
        app.addEventListener("input", (event) => {
            const planInput = event.target.closest("#exercise-plan-request");
            if (planInput) planRequest = planInput.value;
            const textarea = event.target.closest("[data-improvement-input]");
            if (textarea) improvementRequests.set(textarea.dataset.improvementInput, textarea.value);
            const override = event.target.closest("[data-override-reason]");
            if (override) {
                overrideReasons.set(override.dataset.overrideReason, override.value);
                const card = override.closest(".exercise-excluded-card");
                const button = card?.querySelector("[data-force-generate]");
                if (button) button.disabled = !override.value.trim();
            }
        });

        ["#exercise-lesson-search", "#exercise-type-filter", "#exercise-priority-filter", "#exercise-template-status-filter"].forEach((selector) => {
            const element = app.querySelector(selector);
            element.addEventListener(element.tagName === "SELECT" ? "change" : "input", renderLessonList);
        });
        renderLessons();
    }

    document.addEventListener("DOMContentLoaded", () => init());
    document.body.addEventListener("htmx:afterSwap", (event) => init(event.target));
})();
