(() => {
    const API_ROOT = "/api/admin/video-lessons";

    function initialize(root) {
        if (!root || root.dataset.initialized === "true") return;
        root.dataset.initialized = "true";

        const lessonList = root.querySelector("[data-lesson-list]");
        const lessonFilters = root.querySelector("[data-lesson-filters]");
        const status = root.querySelector("[data-lesson-status]");
        const video = root.querySelector("[data-lesson-video]");
        const videoPlaceholder = root.querySelector("[data-video-placeholder]");
        const placeholderText = root.querySelector("[data-video-placeholder-text]");
        const placeholderIcon = root.querySelector("[data-video-placeholder-icon]");
        const spinner = root.querySelector("[data-video-spinner]");
        const stepsList = root.querySelector("[data-lesson-steps]");
        const stepsEmpty = root.querySelector("[data-steps-empty]");
        const language = root.querySelector("[data-lesson-language]");
        const title = root.querySelector("[data-selected-lesson-title]");
        const subtitleToggle = root.querySelector("[data-subtitles-toggle]");
        const trackControl = root.querySelector("[data-subtitle-track-control]");
        const trackSelect = root.querySelector("[data-subtitle-track]");
        const videoStatus = root.querySelector("[data-video-status]");
        const htmlStatus = root.querySelector("[data-html-status]");
        const htmlFrame = root.querySelector("[data-lesson-html]");
        let currentLessonId = null;
        let htmlLoadedFor = null;
        let loadGeneration = 0;
        let selectedCategory = "all";
        let lessons = [];

        const setStatus = (message) => { status.textContent = message; };

        async function getJson(url) {
            const response = await fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } });
            if (!response.ok) throw new Error(response.status === 401 || response.status === 403 ? "Your admin session has expired. Sign in again." : `Request failed (${response.status}).`);
            return response.json();
        }

        function showVideoPlaceholder(message, { loading = false, error = false } = {}) {
            video.hidden = true;
            videoPlaceholder.hidden = false;
            spinner.hidden = !loading;
            placeholderIcon.hidden = loading;
            placeholderIcon.classList.toggle("fa-triangle-exclamation", error);
            placeholderIcon.classList.toggle("fa-circle-play", !error);
            placeholderText.textContent = message;
        }

        function setTab(view) {
            root.querySelectorAll("[data-view-tab]").forEach((tab) => {
                const active = tab.dataset.viewTab === view;
                tab.classList.toggle("active", active);
                tab.setAttribute("aria-selected", String(active));
            });
            root.querySelectorAll("[data-view-panel]").forEach((panel) => {
                const active = panel.dataset.viewPanel === view;
                panel.hidden = !active;
                panel.classList.toggle("active", active);
            });
            if (view === "html" && currentLessonId && htmlLoadedFor !== currentLessonId) {
                htmlStatus.textContent = "Loading HTML lesson…";
                htmlFrame.src = `${API_ROOT}/${encodeURIComponent(currentLessonId)}/html/`;
                htmlLoadedFor = currentLessonId;
            }
        }

        function setSubtitlesEnabled(enabled) {
            video.querySelectorAll("track").forEach((element) => {
                try {
                    element.track.mode = enabled && element.dataset.trackId === trackSelect.value ? "showing" : "disabled";
                } catch (_error) {
                    // Track metadata can briefly be unavailable while the browser loads it.
                }
            });
        }

        function addSubtitleTracks(tracks) {
            video.querySelectorAll("track").forEach((track) => track.remove());
            trackSelect.replaceChildren();
            const usable = tracks.filter((track) => track.format.toLowerCase() === "vtt");
            if (!usable.length) {
                trackControl.hidden = true;
                subtitleToggle.checked = false;
                subtitleToggle.disabled = true;
                videoStatus.textContent = tracks.length ? "Subtitle tracks could not be prepared for browser playback." : "No subtitle tracks are available for this lesson.";
                return;
            }
            subtitleToggle.disabled = false;
            trackControl.hidden = usable.length < 2;
            usable.forEach((track, index) => {
                const label = track.label || track.language_code;
                const option = document.createElement("option");
                option.value = track.id;
                option.textContent = label;
                option.selected = track.is_default || index === 0;
                trackSelect.append(option);

                const element = document.createElement("track");
                element.kind = "subtitles";
                element.label = label;
                element.srclang = track.language_code;
                element.src = track.url;
                element.dataset.trackId = track.id;
                if (option.selected) element.default = true;
                video.append(element);
            });
            subtitleToggle.checked = usable.some((track) => track.is_default) || usable.length > 0;
            setSubtitlesEnabled(subtitleToggle.checked);
            videoStatus.textContent = "";
        }

        function setStepActive(button) {
            stepsList.querySelectorAll("button").forEach((candidate) => candidate.classList.remove("active"));
            if (button) button.classList.add("active");
        }

        function applyLessonFilter() {
            let visible = 0;
            lessonList.querySelectorAll("[data-lesson-id]").forEach((button) => {
                const categories = button.dataset.categorySlugs.split("|").filter(Boolean);
                const matches = selectedCategory === "all" || categories.includes(selectedCategory);
                button.closest("li").hidden = !matches;
                if (matches) visible += 1;
            });
            const empty = lessonList.querySelector("[data-filter-empty]");
            if (empty) {
                empty.hidden = visible > 0;
                empty.textContent = `No lessons for ${lessonFilters.querySelector(`[data-category-filter="${CSS.escape(selectedCategory)}"]`)?.textContent || "this category"}.`;
            }
        }

        function renderCategoryFilters() {
            const categories = new Map();
            lessons.forEach((lesson) => (lesson.word_categories || []).forEach((category) => {
                categories.set(category.slug, category.name);
            }));
            lessonFilters.replaceChildren();
            const addFilter = (slug, label) => {
                const button = document.createElement("button");
                button.type = "button";
                button.className = `video-lesson-filter${slug === selectedCategory ? " active" : ""}`;
                button.dataset.categoryFilter = slug;
                button.setAttribute("aria-pressed", String(slug === selectedCategory));
                button.textContent = label;
                lessonFilters.append(button);
            };
            addFilter("all", "All");
            Array.from(categories.entries()).sort((a, b) => a[1].localeCompare(b[1])).forEach(([slug, name]) => addFilter(slug, name));
        }

        async function loadLesson(id) {
            const generation = ++loadGeneration;
            currentLessonId = id;
            htmlLoadedFor = null;
            htmlFrame.removeAttribute("src");
            stepsList.replaceChildren();
            stepsEmpty.hidden = Boolean(id);
            video.pause();
            video.removeAttribute("src");
            video.querySelectorAll("track").forEach((track) => track.remove());
            video.load();
            videoStatus.textContent = "";
            language.textContent = "";
            title.textContent = id ? "Loading lesson…" : "Select a lesson";
            if (!id) {
                lessonList.querySelectorAll("[data-lesson-id]").forEach((button) => button.classList.remove("active"));
                subtitleToggle.checked = false;
                subtitleToggle.disabled = true;
                trackControl.hidden = true;
                showVideoPlaceholder("Select a lesson to load its video");
                setStatus("");
                return;
            }

            const selectedButton = lessonList.querySelector(`[data-lesson-id="${CSS.escape(id)}"]`);
            lessonList.querySelectorAll("[data-lesson-id]").forEach((button) => button.classList.toggle("active", button === selectedButton));
            showVideoPlaceholder("Preparing lesson video…", { loading: true });
            setStatus("");

            try {
                const lesson = await getJson(`${API_ROOT}/${encodeURIComponent(id)}`);
                if (generation !== loadGeneration) return;
                title.textContent = `${lesson.lesson_order}. ${lesson.name}`;
                const videoAsset = lesson.assets.find((asset) => asset.kind === "video");
                if (!videoAsset) throw new Error("This lesson has no video asset.");
                language.textContent = `${lesson.language_pair.native.name} → ${lesson.language_pair.target.name}`;

                lesson.steps.forEach((step) => {
                    const item = document.createElement("li");
                    const button = document.createElement("button");
                    button.type = "button";
                    button.className = "video-lesson-step-button";
                    button.textContent = `${step.step_number}. ${step.title}`;
                    button.disabled = !step.timings.length;
                    button.title = button.disabled ? "No video timing is available for this step" : `Play from ${step.title}`;
                    button.addEventListener("click", () => {
                        const timing = step.timings[0];
                        if (!timing) return;
                        video.currentTime = timing.start_ms / 1000;
                        video.play().catch(() => {});
                        setStepActive(button);
                    });
                    item.append(button);
                    stepsList.append(item);
                });
                stepsEmpty.hidden = lesson.steps.length > 0;
                addSubtitleTracks(lesson.subtitle_tracks);
                video.src = `${API_ROOT}/${encodeURIComponent(id)}/assets/${encodeURIComponent(videoAsset.id)}`;
                video.load();
            } catch (error) {
                if (generation !== loadGeneration) return;
                title.textContent = "Lesson unavailable";
                showVideoPlaceholder(error.message || "Unable to load this lesson.", { error: true });
                setStatus(error.message || "Unable to load this lesson.");
            }
        }

        lessonList.addEventListener("click", (event) => {
            const button = event.target.closest("[data-lesson-id]");
            if (button) loadLesson(button.dataset.lessonId);
        });
        lessonFilters.addEventListener("click", (event) => {
            const button = event.target.closest("[data-category-filter]");
            if (!button) return;
            selectedCategory = button.dataset.categoryFilter;
            lessonFilters.querySelectorAll("[data-category-filter]").forEach((filter) => {
                const active = filter === button;
                filter.classList.toggle("active", active);
                filter.setAttribute("aria-pressed", String(active));
            });
            applyLessonFilter();
            const current = lessons.find((lesson) => lesson.id === currentLessonId);
            if (current && selectedCategory !== "all" && !(current.word_categories || []).some((category) => category.slug === selectedCategory)) {
                loadLesson("");
            }
        });
        subtitleToggle.addEventListener("change", () => setSubtitlesEnabled(subtitleToggle.checked));
        trackSelect.addEventListener("change", () => setSubtitlesEnabled(subtitleToggle.checked));
        root.querySelectorAll("[data-view-tab]").forEach((tab) => tab.addEventListener("click", () => setTab(tab.dataset.viewTab)));
        video.addEventListener("loadeddata", () => {
            video.hidden = false;
            videoPlaceholder.hidden = true;
            setSubtitlesEnabled(subtitleToggle.checked);
        });
        video.addEventListener("error", () => {
            if (video.currentSrc) showVideoPlaceholder("The video could not be loaded. Check media access and try again.", { error: true });
        });
        htmlFrame.addEventListener("load", () => {
            if (htmlFrame.src) htmlStatus.textContent = "HTML lesson loaded. Scripts are disabled in this preview.";
        });

        getJson(API_ROOT).then((lessonData) => {
            lessons = lessonData;
            lessonList.replaceChildren();
            if (!lessonData.length) {
                const empty = document.createElement("li");
                empty.className = "video-lesson-list-empty";
                empty.textContent = "No imported lessons yet.";
                lessonList.append(empty);
                setStatus("No imported lessons are available yet.");
                return;
            }
            renderCategoryFilters();
            lessonData.forEach((lesson) => {
                const item = document.createElement("li");
                const button = document.createElement("button");
                button.type = "button";
                button.className = "video-lesson-list-button";
                button.dataset.lessonId = lesson.id;
                button.dataset.categorySlugs = (lesson.word_categories || []).map((category) => category.slug).join("|");
                button.innerHTML = `<span class="video-lesson-list-title"><span class="video-lesson-list-order"></span><span class="video-lesson-list-name"></span></span><span class="video-lesson-list-languages"></span>`;
                button.querySelector(".video-lesson-list-order").textContent = `${lesson.lesson_order}. `;
                button.querySelector(".video-lesson-list-name").textContent = lesson.name;
                button.querySelector(".video-lesson-list-languages").textContent = `${lesson.native_language.code} → ${lesson.target_language.code}`;
                item.append(button);
                lessonList.append(item);
            });
            const noMatch = document.createElement("li");
            noMatch.className = "video-lesson-list-empty";
            noMatch.dataset.filterEmpty = "true";
            noMatch.hidden = true;
            lessonList.append(noMatch);
            applyLessonFilter();
            setStatus("Choose a lesson from the list.");
        }).catch((error) => {
            lessonList.replaceChildren();
            const item = document.createElement("li");
            item.className = "video-lesson-list-empty";
            item.textContent = error.message || "Unable to load lessons.";
            lessonList.append(item);
            setStatus(error.message || "Unable to load lessons.");
        });
    }

    function initializeCurrentPage() {
        initialize(document.querySelector("[data-video-lessons-root]"));
    }

    document.addEventListener("DOMContentLoaded", initializeCurrentPage);
    document.addEventListener("htmx:afterSwap", initializeCurrentPage);
})();
