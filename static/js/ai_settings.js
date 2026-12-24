(() => {
    const api = async (url, options = {}) => {
        const response = await fetch(url, {
            ...options,
            headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        });
        const body = await response.json();
        if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
        return body;
    };

    async function initAiSettings(root = document) {
        const provider = root.querySelector("#ai-provider");
        const model = root.querySelector("#ai-model");
        const modelList = root.querySelector("#ai-model-list");
        const status = root.querySelector("#ai-settings-status");
        if (!provider || provider.dataset.initialized) return;
        provider.dataset.initialized = "true";

        const setStatus = (message, isError = false) => {
            status.textContent = message;
            status.classList.toggle("error-message", isError);
        };
        const loadModels = async (selected = "") => {
            modelList.replaceChildren();
            model.placeholder = "Loading models…";
            try {
                const result = await api(`/api/admin/ai-settings/models?provider=${encodeURIComponent(provider.value)}`);
                modelList.replaceChildren(...result.models.map((id) => new Option(id, id)));
                model.value = selected;
                model.placeholder = "Choose or enter a model ID";
                if (!result.models.length) setStatus("No models were returned. Check provider access or enter a model ID manually.", true);
                return result.models.length;
            } catch (error) {
                modelList.replaceChildren();
                model.value = selected;
                model.placeholder = "Enter a model ID";
                setStatus(error.message, true);
                return 0;
            }
        };

        try {
            const settings = await api("/api/admin/ai-settings");
            provider.value = settings.provider;
            await loadModels(settings.model);
            setStatus(settings.keyConfigured
                ? `Using ${provider.options[provider.selectedIndex].text}. API key is configured on the server.`
                : `No API key found for ${provider.options[provider.selectedIndex].text}. Add it to the server .env.`,
                !settings.keyConfigured);

            const decisionModelsBox = root.querySelector("#decision-models");
            const decisionSelectedCount = root.querySelector("#decision-selected-count");
            const decisionStatus = root.querySelector("#decision-model-status");
            const decisionSetStatus = (message, isError = false) => {
                if (!decisionStatus) return;
                decisionStatus.textContent = message;
                decisionStatus.classList.toggle("error-message", isError);
            };
            // Priority order = order in which models are checked.
            let decisionOrder = [];
            const checkedDecisionModels = () =>
                [...decisionModelsBox.querySelectorAll("input[type=checkbox]:checked")].map((cb) => cb.value);
            const syncDecisionOrder = () => {
                if (!decisionModelsBox) return;
                const checked = new Set(checkedDecisionModels());
                decisionOrder = decisionOrder.filter((id) => checked.has(id));
                checked.forEach((id) => { if (!decisionOrder.includes(id)) decisionOrder.push(id); });
                if (decisionSelectedCount) decisionSelectedCount.textContent = decisionOrder.length
                    ? `${decisionOrder.length} selected — priority order: ${decisionOrder.join(" → ")}`
                    : "No decision models selected.";
            };
            const loadDecisionModels = async (selected = []) => {
                if (!decisionModelsBox) return 0;
                try {
                decisionModelsBox.replaceChildren();
                decisionOrder = [...selected];
                const optionRow = (id) => {
                    const label = document.createElement("label");
                    label.className = "decision-model-option";
                    const checkbox = document.createElement("input");
                    checkbox.type = "checkbox";
                    checkbox.value = id;
                    checkbox.checked = selected.includes(id);
                    const name = document.createElement("span");
                    name.textContent = id;
                    label.append(checkbox, name);
                    return label;
                };
                    const result = await api("/api/admin/ai-settings/decision-models");
                    const extras = selected.filter((id) => !result.models.includes(id));
                    decisionModelsBox.append(...result.models.map(optionRow), ...extras.map(optionRow));
                    syncDecisionOrder();
                    if (!result.models.length) {
                        decisionSetStatus("OpenRouter returned no models for the Decisions API.", true);
                    } else if (extras.length) {
                        decisionSetStatus(`Loaded ${result.models.length} decision models. Saved but not in the catalog: ${extras.join(", ")}.`, true);
                    } else {
                        decisionSetStatus(`Loaded ${result.models.length} OpenRouter decision models.`);
                    }
                    return result.models.length;
                } catch (error) {
                    decisionModelsBox.replaceChildren();
                    const failure = document.createElement("p");
                    failure.className = "ai-settings-help";
                    failure.textContent = "Could not load decision models.";
                    decisionModelsBox.append(failure);
                    decisionSetStatus(error.message, true);
                    return 0;
                }
            };
            decisionModelsBox?.addEventListener("change", syncDecisionOrder);
            decisionSetStatus("Loading OpenRouter decision models…");
            await loadDecisionModels(settings.decisionModels || [settings.decisionModel]);

            root.querySelector("#decision-refresh-models").addEventListener("click", async () => {
                const count = await loadDecisionModels(decisionOrder);
                if (count) decisionSetStatus(`${count} OpenRouter decision models loaded.`);
            });
            root.querySelector("#decision-save-model").addEventListener("click", async () => {
                try {
                    syncDecisionOrder();
                    if (!decisionOrder.length) throw new Error("Select at least one decision model.");
                    const saved = await api("/api/admin/ai-settings/decision-model", {
                        method: "PUT",
                        body: JSON.stringify({ provider: "openrouter", models: decisionOrder }),
                    });
                    decisionSetStatus(`Saved decision model chain: ${saved.models.join(" → ")}.`);
                } catch (error) {
                    decisionSetStatus(error.message, true);
                }
            });
            root.querySelector("#decision-test-model").addEventListener("click", async (event) => {
                const button = event.currentTarget;
                button.disabled = true;
                decisionSetStatus("Testing decision model connection…");
                try {
                    syncDecisionOrder();
                    if (!decisionOrder.length) throw new Error("Select at least one decision model.");
                    const result = await api("/api/admin/ai-settings/decision-model/test", {
                        method: "POST",
                        body: JSON.stringify({ model: decisionOrder[0] }),
                    });
                    decisionSetStatus(`Decision API succeeded via ${decisionOrder[0]}: ${JSON.stringify(result.result.answers || result.result)}`);
                } catch (error) {
                    decisionSetStatus(error.message, true);
                } finally {
                    button.disabled = false;
                }
            });
        } catch (error) {
            setStatus(error.message, true);
        }

        provider.addEventListener("change", async () => {
            model.value = "";
            await loadModels();
            const keyStatus = await api(`/api/admin/ai-settings?provider=${encodeURIComponent(provider.value)}`);
            setStatus(keyStatus.keyConfigured ? "Models loaded." : "Add this provider’s API key to the server .env.", !keyStatus.keyConfigured);
        });
        root.querySelector("#ai-refresh-models").addEventListener("click", async () => {
            const count = await loadModels(model.value);
            if (count) setStatus(`${count} models loaded.`);
        });
        root.querySelector("#ai-save-settings").addEventListener("click", async () => {
            try {
                if (!model.value.trim()) throw new Error("Choose or enter a model ID.");
                const saved = await api("/api/admin/ai-settings", {
                    method: "PUT",
                    body: JSON.stringify({ provider: provider.value, model: model.value.trim() }),
                });
                setStatus(`Saved ${provider.options[provider.selectedIndex].text} / ${saved.model}.`);
            } catch (error) {
                setStatus(error.message, true);
            }
        });
        root.querySelector("#ai-test-connection").addEventListener("click", async (event) => {
            const button = event.currentTarget;
            button.disabled = true;
            setStatus("Testing provider connection…");
            try {
                const result = await api("/api/admin/ai-settings/test", {
                    method: "POST",
                    body: JSON.stringify({ provider: provider.value, model: model.value.trim() }),
                });
                setStatus(`Connection succeeded: ${result.response}`);
            } catch (error) {
                setStatus(error.message, true);
            } finally {
                button.disabled = false;
            }
        });
    }

    document.addEventListener("DOMContentLoaded", () => initAiSettings());
    document.body.addEventListener("htmx:afterSwap", (event) => initAiSettings(event.target));
})();
