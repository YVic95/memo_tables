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
