let currentSessionId = null;
let lastQuestion = "";  // last submitted chat question (recalled with ↑ in an empty input)

document.addEventListener("DOMContentLoaded", () => {
    const fileInput = document.getElementById("file-input");
    const uploadZone = document.getElementById("upload-zone");
    const urlInput = document.getElementById("url-input");
    const connectUrlBtn = document.getElementById("connect-url-btn");
    const statusDot = document.getElementById("status-dot");
    const connectionStatus = document.getElementById("connection-status");
    const chatHistory = document.getElementById("chat-history");
    const chatInput = document.getElementById("chat-input");
    const sendBtn = document.getElementById("send-btn");

    function setConnected(name) {
        statusDot.className = "w-2 h-2 rounded-full bg-emerald-400";
        connectionStatus.textContent = "Connected to " + name;
        loadHistory();
        loadSchema();
        loadGlossary();
        loadSuggestions();
    }

    // --- Query Suggestions / Autocomplete ---
    let suggestions = [];           // schema-aware starter questions from the backend
    let suggestActive = -1;         // highlighted item index in the dropdown
    let suggestItems = [];          // currently shown items [{type:'q'|'t', text}]
    const suggestBox = document.getElementById("suggest-box");

    async function loadSuggestions() {
        if (!currentSessionId) return;
        try {
            const res = await fetch(`/api/suggestions?session_id=${currentSessionId}`);
            const data = await res.json();
            suggestions = data.suggestions || [];
            renderStarterChips(suggestions);
        } catch (e) { /* non-fatal */ }
    }

    // Clickable starter-question chips inside the empty-state onboarding.
    function renderStarterChips(items) {
        const empty = document.getElementById("empty-state");
        if (!empty || !items.length || document.getElementById("starter-chips")) return;
        const wrap = document.createElement("div");
        wrap.id = "starter-chips";
        wrap.className = "mt-stack-lg w-full max-w-[760px]";
        wrap.innerHTML =
            `<p class="text-label-xs font-label-xs text-on-surface-variant mb-stack-md">Try asking</p>` +
            `<div class="flex flex-wrap gap-2 justify-center">` +
            items.slice(0, 8).map((q) =>
                `<button type="button" class="starter-chip text-left bg-surface-container-low/60 border border-outline-variant/50 hover:border-primary/60 hover:bg-primary/5 rounded-full px-3 py-1.5 text-body-md text-on-surface transition-all"
                    data-q="${escapeHtml(q)}">${escapeHtml(q)}</button>`).join("") +
            `</div>`;
        empty.appendChild(wrap);
        wrap.querySelectorAll(".starter-chip").forEach((b) => {
            b.addEventListener("click", () => { chatInput.value = b.dataset.q; sendChat(); });
        });
    }

    // Compute the dropdown items for the current input text.
    function computeSuggestItems() {
        const val = chatInput.value.trim();
        const low = val.toLowerCase();
        const items = [];
        if (!val) {
            suggestions.slice(0, 8).forEach((s) => items.push({ type: "q", text: s }));
        } else {
            suggestions.filter((s) => s.toLowerCase().includes(low)).slice(0, 6)
                .forEach((s) => items.push({ type: "q", text: s }));
            // Schema term matches for the word being typed.
            const lastWord = low.split(/\s+/).pop();
            if (lastWord && lastWord.length >= 2 && schemaData) {
                const tables = (schemaData.tables || []).concat(schemaData.views || []);
                tables.filter((t) => t.name.toLowerCase().includes(lastWord)).slice(0, 5)
                    .forEach((t) => items.push({ type: "t", text: t.name }));
            }
        }
        return items.slice(0, 10);
    }

    function showSuggestBox() {
        suggestItems = computeSuggestItems();
        if (!suggestItems.length) { hideSuggestBox(); return; }
        suggestActive = -1;
        suggestBox.innerHTML = suggestItems.map((it, i) => {
            const icon = it.type === "t" ? "table" : "auto_awesome";
            const hint = it.type === "t" ? `<span class="text-label-xs text-outline ml-auto">table</span>` : "";
            return `<button type="button" data-i="${i}" class="suggest-item w-full text-left flex items-center gap-2 px-3 py-2 hover:bg-white/5 ${i === suggestActive ? "bg-white/10" : ""}">
                <span class="material-symbols-outlined text-[15px] ${it.type === "t" ? "text-secondary" : "text-primary"}">${icon}</span>
                <span class="text-body-md text-on-surface truncate">${escapeHtml(it.text)}</span>${hint}
            </button>`;
        }).join("");
        suggestBox.classList.remove("hidden");
    }

    function hideSuggestBox() {
        suggestBox.classList.add("hidden");
        suggestActive = -1;
        suggestItems = [];
    }

    function highlightSuggest() {
        [...suggestBox.querySelectorAll(".suggest-item")].forEach((el, i) => {
            el.classList.toggle("bg-white/10", i === suggestActive);
            if (i === suggestActive) el.scrollIntoView({ block: "nearest" });
        });
    }

    function acceptSuggest(item) {
        if (!item) return;
        if (item.type === "t") {
            // Insert the table name at the end of what's typed and keep going.
            const cur = chatInput.value;
            chatInput.value = (cur && !cur.endsWith(" ")) ? cur + " " + item.text : cur + item.text;
            chatInput.focus();
            chatInput.selectionStart = chatInput.selectionEnd = chatInput.value.length;
            showSuggestBox();
        } else {
            chatInput.value = item.text;
            hideSuggestBox();
            sendChat();
        }
    }

    chatInput.addEventListener("input", () => { if (document.activeElement === chatInput) showSuggestBox(); });
    chatInput.addEventListener("focus", () => { if (!chatInput.value.trim()) showSuggestBox(); });
    suggestBox.addEventListener("mousedown", (e) => {
        // mousedown (not click) so it fires before the input blur hides the box
        const it = e.target.closest(".suggest-item");
        if (it) { e.preventDefault(); acceptSuggest(suggestItems[+it.dataset.i]); }
    });
    document.addEventListener("click", (e) => {
        if (!suggestBox.contains(e.target) && e.target !== chatInput) hideSuggestBox();
    });

    // --- Business Glossary (semantic layer) ---
    async function loadGlossary() {
        if (!currentSessionId) return;
        try {
            const res = await fetch(`/api/glossary?session_id=${currentSessionId}`);
            const data = await res.json();
            renderGlossary(data.glossary || []);
        } catch (e) { /* non-fatal */ }
    }

    function renderGlossary(items) {
        const list = document.getElementById("glossary-list");
        if (!list) return;
        if (!items.length) {
            list.innerHTML = `<p class="text-label-xs font-label-xs text-outline">No terms yet. Define business terms so the AI maps them to SQL.</p>`;
            return;
        }
        list.innerHTML = items.map((g) => `
            <div class="group bg-surface-container-low/50 border border-white/10 rounded-lg px-2 py-1.5">
                <div class="flex items-center gap-1">
                    <span class="text-body-md text-primary font-semibold flex-1 truncate">${escapeHtml(g.term)}</span>
                    <button type="button" class="glossary-del material-symbols-outlined text-[14px] text-outline hover:text-error opacity-0 group-hover:opacity-100 transition-opacity"
                        data-term="${escapeHtml(g.term)}" title="Delete">delete</button>
                </div>
                <div class="text-label-xs font-label-xs text-on-surface-variant break-words">${escapeHtml(g.definition)}</div>
            </div>`).join("");
    }

    async function addGlossaryTerm() {
        if (!currentSessionId) { alert("Connect to a database first."); return; }
        const termEl = document.getElementById("glossary-term");
        const defEl = document.getElementById("glossary-def");
        const term = termEl.value.trim();
        const definition = defEl.value.trim();
        if (!term || !definition) { alert("Enter both a term and a definition."); return; }
        try {
            const res = await fetch("/api/glossary", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ session_id: currentSessionId, term, definition }),
            });
            const data = await res.json();
            if (!res.ok) { alert("Error: " + (data.error || "failed")); return; }
            termEl.value = "";
            defEl.value = "";
            renderGlossary(data.glossary || []);
        } catch (e) { alert("Failed to save term."); }
    }

    async function deleteGlossaryTerm(term) {
        if (!currentSessionId) return;
        try {
            const res = await fetch(`/api/glossary?session_id=${currentSessionId}&term=${encodeURIComponent(term)}`, { method: "DELETE" });
            const data = await res.json();
            renderGlossary(data.glossary || []);
        } catch (e) { /* ignore */ }
    }

    document.getElementById("glossary-add").addEventListener("click", addGlossaryTerm);
    document.getElementById("glossary-list").addEventListener("click", (e) => {
        const del = e.target.closest(".glossary-del");
        if (del) deleteGlossaryTerm(del.dataset.term);
    });

    // --- Saved Connections (persist across restarts) ---
    async function loadConnections() {
        try {
            const res = await fetch("/api/connections");
            const data = await res.json();
            renderConnections(data.connections || [], data.active || []);
        } catch (e) { /* non-fatal */ }
    }

    function renderConnections(items, active) {
        const wrap = document.getElementById("saved-connections-wrap");
        const list = document.getElementById("saved-connections");
        if (!items.length) { wrap.classList.add("hidden"); return; }
        wrap.classList.remove("hidden");
        const activeSet = new Set(active);
        list.innerHTML = items.map((c) => {
            const icon = c.kind === "url" ? "dns" : "database";
            const when = c.last_used_at ? formatHistoryTime(c.last_used_at) : "";
            const isActive = activeSet.has(c.session_id) || c.session_id === currentSessionId;
            return `
            <div class="saved-conn group flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-white/5 cursor-pointer"
                data-id="${escapeHtml(c.session_id)}" data-name="${escapeHtml(c.name || "Database")}" title="Reconnect to ${escapeHtml(c.name || "")}">
                <span class="material-symbols-outlined text-[15px] text-secondary">${icon}</span>
                <div class="flex-1 min-w-0">
                    <div class="text-body-md text-on-surface truncate">${escapeHtml(c.name || "Database")}</div>
                    <div class="text-label-xs font-label-xs text-outline truncate">${when}</div>
                </div>
                <span class="w-1.5 h-1.5 rounded-full bg-emerald-400 ${isActive ? "" : "hidden"}"></span>
                <button type="button" class="conn-delete material-symbols-outlined text-[14px] text-outline hover:text-error opacity-0 group-hover:opacity-100 transition-opacity"
                    data-id="${escapeHtml(c.session_id)}" title="Delete saved connection">delete</button>
            </div>`;
        }).join("");
    }

    async function activateConnection(sessionId, name) {
        try {
            const res = await fetch(`/api/connections/activate?session_id=${encodeURIComponent(sessionId)}`, { method: "POST" });
            const data = await res.json();
            if (!res.ok) { alert("Reconnect failed: " + (data.error || "unknown")); return false; }
            currentSessionId = sessionId;
            hideEmptyState();
            setConnected(data.name || name || "Database");  // loads history + schema
            loadConnections();
            return true;
        } catch (e) {
            alert("Reconnect failed.");
            return false;
        }
    }

    async function deleteConnection(sessionId) {
        if (!confirm("Delete this saved connection? Uploaded files will be removed.")) return;
        try {
            await fetch(`/api/connections?session_id=${encodeURIComponent(sessionId)}`, { method: "DELETE" });
            if (sessionId === currentSessionId) {
                currentSessionId = null;
                statusDot.className = "w-2 h-2 rounded-full bg-red-400";
                connectionStatus.textContent = "Not Connected";
            }
            loadConnections();
        } catch (e) { /* ignore */ }
    }

    document.getElementById("saved-connections").addEventListener("click", (e) => {
        const del = e.target.closest(".conn-delete");
        if (del) { e.stopPropagation(); deleteConnection(del.dataset.id); return; }
        const row = e.target.closest(".saved-conn");
        if (row) activateConnection(row.dataset.id, row.dataset.name);
    });

    // On load: list saved connections and auto-reconnect to the most recent one, so the
    // user doesn't have to re-upload after a server restart (Task 12 — persistence).
    (async function initConnections() {
        try {
            const res = await fetch("/api/connections");
            const data = await res.json();
            const items = data.connections || [];
            renderConnections(items, data.active || []);
            if (!currentSessionId && items.length) {
                await activateConnection(items[0].session_id, items[0].name);
            }
        } catch (e) { /* ignore */ }
    })();

    // --- Schema Browser ---
    let schemaData = null;  // { tables: [...], views: [...] }

    async function loadSchema() {
        if (!currentSessionId) return;
        const tree = document.getElementById("schema-tree");
        tree.innerHTML = `<p class="text-label-xs font-label-xs text-outline">Loading schema…</p>`;
        try {
            const res = await fetch(`/api/schema?session_id=${currentSessionId}`);
            const data = await res.json();
            if (!res.ok) {
                tree.innerHTML = `<p class="text-label-xs font-label-xs text-error">${escapeHtml(data.error || "Failed to load schema.")}</p>`;
                return;
            }
            schemaData = data.schema || { tables: [], views: [] };
            renderSchema(document.getElementById("schema-search").value || "");
        } catch (e) {
            tree.innerHTML = `<p class="text-label-xs font-label-xs text-error">Failed to load schema.</p>`;
        }
    }

    function renderSchema(filter) {
        const tree = document.getElementById("schema-tree");
        if (!schemaData) { tree.innerHTML = ""; return; }
        const q = (filter || "").trim().toLowerCase();
        // Treat views like tables (tagged) so they show in the same tree.
        const all = (schemaData.tables || [])
            .concat((schemaData.views || []).map((v) => ({ ...v, isView: true })));
        const matches = all.filter((t) => {
            if (!q) return true;
            if (t.name.toLowerCase().includes(q)) return true;
            return (t.columns || []).some((c) => c.name.toLowerCase().includes(q));
        });
        if (!matches.length) {
            tree.innerHTML = `<p class="text-label-xs font-label-xs text-outline">No matching tables or columns.</p>`;
            return;
        }
        // Auto-expand when searching so matches are visible.
        tree.innerHTML = matches.map((t) => schemaTableHtml(t, !!q)).join("");
    }

    function schemaTableHtml(t, expanded) {
        const icon = t.isView ? "visibility" : "table";
        const cols = (t.columns || []).map((c) => {
            const fk = c.foreign_key
                ? ` → ${escapeHtml(c.foreign_key.ref_table || "")}` : "";
            const keyIcon = c.primary_key ? "key" : (c.foreign_key ? "link" : "remove");
            const keyColor = c.primary_key ? "text-primary" : (c.foreign_key ? "text-tertiary" : "text-outline");
            return `
            <button type="button" class="schema-insert w-full text-left flex items-center gap-1.5 px-1 py-0.5 rounded hover:bg-white/5"
                data-name="${escapeHtml(t.name)}.${escapeHtml(c.name)}" title="Insert ${escapeHtml(t.name)}.${escapeHtml(c.name)}">
                <span class="material-symbols-outlined text-[12px] ${keyColor}">${keyIcon}</span>
                <span class="text-label-xs font-label-xs text-on-surface-variant truncate flex-1">${escapeHtml(c.name)}${fk}</span>
                <span class="text-label-xs font-label-xs text-outline truncate max-w-[80px]">${escapeHtml(c.type || "")}</span>
            </button>`;
        }).join("");
        return `
        <div class="schema-table">
            <div class="flex items-center gap-1 px-1 py-1 rounded hover:bg-white/5">
                <button type="button" class="schema-toggle material-symbols-outlined text-[16px] text-outline transition-transform ${expanded ? "rotate-90" : ""}">chevron_right</button>
                <span class="material-symbols-outlined text-[14px] text-secondary">${icon}</span>
                <button type="button" class="schema-data flex-1 text-left text-body-md text-on-surface truncate hover:text-primary"
                    data-table="${escapeHtml(t.name)}" title="View ${escapeHtml(t.name)} data (no AI)">${escapeHtml(t.name)}</button>
                <button type="button" class="schema-insert material-symbols-outlined text-[14px] text-outline hover:text-primary"
                    data-name="${escapeHtml(t.name)}" title="Insert ${escapeHtml(t.name)} into chat">add</button>
                <button type="button" class="schema-explore material-symbols-outlined text-[15px] text-outline hover:text-primary"
                    data-table="${escapeHtml(t.name)}" title="Explore records (relationship tree)">account_tree</button>
                <span class="text-label-xs font-label-xs text-outline">${(t.columns || []).length}</span>
            </div>
            <div class="schema-cols pl-6 ${expanded ? "" : "hidden"}">${cols}</div>
        </div>`;
    }

    function insertIntoChat(text) {
        const cur = chatInput.value;
        chatInput.value = (cur && !cur.endsWith(" ")) ? cur + " " + text : cur + text;
        chatInput.focus();
        chatInput.selectionStart = chatInput.selectionEnd = chatInput.value.length;
    }

    document.getElementById("schema-tree").addEventListener("click", (e) => {
        const toggle = e.target.closest(".schema-toggle");
        if (toggle) {
            const cols = toggle.closest(".schema-table").querySelector(".schema-cols");
            if (cols) cols.classList.toggle("hidden");
            toggle.classList.toggle("rotate-90");
            return;
        }
        const explore = e.target.closest(".schema-explore");
        if (explore) { openRecordsExplorer(explore.dataset.table); return; }
        const dataBtn = e.target.closest(".schema-data");
        if (dataBtn) { openTableData(dataBtn.dataset.table); return; }
        const insert = e.target.closest(".schema-insert");
        if (insert) insertIntoChat(insert.dataset.name || "");
    });
    document.getElementById("schema-search").addEventListener("input", (e) => renderSchema(e.target.value));
    document.getElementById("schema-refresh").addEventListener("click", loadSchema);
    document.getElementById("nav-schema").addEventListener("click", (e) => {
        e.preventDefault();
        if (!schemaData) loadSchema();
        document.getElementById("schema-panel").scrollIntoView({ behavior: "smooth", block: "nearest" });
        document.getElementById("schema-search").focus();
    });

    // --- Records Relationship Explorer (FK-driven, lazy-loaded tree of actual data) ---
    async function fetchJson(url) {
        const res = await fetch(url);
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Request failed");
        return data;
    }

    function pkValuesOf(row, pkCols) {
        const o = {};
        (pkCols || []).forEach((c) => (o[c] = row[c]));
        return o;
    }

    // A short human label for a record: its pk(s) + the first couple of other short fields.
    function recordSummary(row, pkCols) {
        const parts = [];
        (pkCols || []).forEach((pc) => parts.push(`${pc}=${row[pc]}`));
        Object.keys(row)
            .filter((k) => !(pkCols || []).includes(k))
            .slice(0, 2)
            .forEach((k) => {
                const v = row[k];
                if (v !== null && v !== undefined && String(v).length <= 40) parts.push(`${k}: ${v}`);
            });
        return parts.join("  ·  ");
    }

    function recordNodeHtml(table, row, pkCols) {
        const hasPk = (pkCols || []).length > 0;
        const pk = pkValuesOf(row, pkCols);
        const label = escapeHtml(recordSummary(row, pkCols) || JSON.stringify(row).slice(0, 60));
        return `
        <div class="rec-node">
            <div class="rec-node-head flex items-center gap-1 px-1 py-1 rounded hover:bg-white/5 cursor-pointer"
                data-table="${escapeHtml(table)}" data-haspk="${hasPk ? 1 : 0}"
                data-pk="${escapeHtml(JSON.stringify(pk))}" data-row="${escapeHtml(JSON.stringify(row))}" data-loaded="0">
                <span class="rec-chevron material-symbols-outlined text-[16px] text-outline">chevron_right</span>
                <span class="material-symbols-outlined text-[14px] text-secondary">table_rows</span>
                <span class="text-body-md text-on-surface truncate flex-1">${label}</span>
            </div>
            <div class="rec-children pl-4 ml-2 border-l border-white/10 hidden"></div>
        </div>`;
    }

    function recordFieldsHtml(row) {
        return `<div class="text-label-xs font-label-xs px-1 py-1 space-y-0.5">` +
            Object.entries(row).map(([k, v]) =>
                `<div class="flex gap-2"><span class="text-outline min-w-[100px]">${escapeHtml(k)}</span>` +
                `<span class="text-on-surface-variant truncate">${escapeHtml(v === null || v === undefined ? "∅" : String(v))}</span></div>`
            ).join("") + `</div>`;
    }

    function renderChildGroups(container, groups) {
        if (!groups.length) {
            container.innerHTML = `<p class="text-label-xs font-label-xs text-outline px-1 py-1">No related child records.</p>`;
            return;
        }
        container.innerHTML = groups.map((g) => {
            const rows = g.rows || [];
            const nodes = rows.length
                ? rows.map((r) => recordNodeHtml(g.child_table, r, g.pk_cols || [])).join("")
                : `<p class="text-label-xs font-label-xs text-outline px-1">(none)</p>`;
            return `
            <div class="mt-1">
                <div class="flex items-center gap-1 text-label-xs font-label-xs text-tertiary px-1 py-0.5">
                    <span class="material-symbols-outlined text-[13px]">subdirectory_arrow_right</span>
                    ${escapeHtml(g.child_table)} <span class="text-outline">(${rows.length})</span>
                </div>
                <div class="pl-2">${nodes}</div>
            </div>`;
        }).join("");
    }

    async function recExpandHandler(e) {
        const head = e.target.closest(".rec-node-head");
        if (!head) return;
        const childrenEl = head.parentElement.querySelector(".rec-children");
        const chev = head.querySelector(".rec-chevron");
        if (!childrenEl.classList.contains("hidden")) {
            childrenEl.classList.add("hidden");
            chev.textContent = "chevron_right";
            return;
        }
        childrenEl.classList.remove("hidden");
        chev.textContent = "expand_more";
        if (head.dataset.loaded === "1") return;
        head.dataset.loaded = "1";

        const row = JSON.parse(head.dataset.row || "{}");
        childrenEl.innerHTML = recordFieldsHtml(row) + `<div class="rec-child-groups"></div>`;
        const groupsEl = childrenEl.querySelector(".rec-child-groups");
        if (head.dataset.haspk !== "1") {
            groupsEl.innerHTML = `<p class="text-label-xs font-label-xs text-outline px-1">No primary key — can't follow child relationships.</p>`;
            return;
        }
        groupsEl.innerHTML = `<p class="text-label-xs font-label-xs text-outline px-1 py-1">Loading related records…</p>`;
        try {
            const data = await fetchJson(`/api/records/children?session_id=${currentSessionId}` +
                `&table=${encodeURIComponent(head.dataset.table)}&pk=${encodeURIComponent(head.dataset.pk)}`);
            renderChildGroups(groupsEl, data.children || []);
        } catch (err) {
            groupsEl.innerHTML = `<p class="text-label-xs font-label-xs text-error px-1">${escapeHtml(err.message)}</p>`;
        }
    }

    function ensureRecordsModal() {
        if (document.getElementById("rec-modal")) return;
        const modal = document.createElement("div");
        modal.id = "rec-modal";
        modal.className = "hidden fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm";
        modal.innerHTML = `
        <div class="bg-surface-container border border-outline-variant/50 rounded-xl shadow-2xl w-full max-w-[780px] max-h-[82vh] flex flex-col">
            <div class="flex items-center justify-between px-4 py-3 border-b border-white/10">
                <h3 id="rec-modal-title" class="font-headline-sm text-headline-sm text-on-surface flex items-center gap-2">
                    <span class="material-symbols-outlined text-[18px] text-primary">account_tree</span> Records
                </h3>
                <button id="rec-modal-close" class="material-symbols-outlined text-on-surface-variant hover:text-primary transition-colors">close</button>
            </div>
            <div id="rec-modal-body" class="p-3 overflow-y-auto"></div>
        </div>`;
        document.body.appendChild(modal);
        document.getElementById("rec-modal-body").addEventListener("click", recExpandHandler);
        document.getElementById("rec-modal-close").addEventListener("click", () => modal.classList.add("hidden"));
        modal.addEventListener("click", (e) => { if (e.target === modal) modal.classList.add("hidden"); });
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape") modal.classList.add("hidden");
        });
    }

    async function openRecordsExplorer(table) {
        if (!currentSessionId) { alert("Connect to a database first."); return; }
        ensureRecordsModal();
        const modal = document.getElementById("rec-modal");
        const body = document.getElementById("rec-modal-body");
        document.getElementById("rec-modal-title").innerHTML =
            `<span class="material-symbols-outlined text-[18px] text-primary">account_tree</span> Records — ${escapeHtml(table)}`;
        body.innerHTML = `<p class="text-label-xs font-label-xs text-outline">Loading…</p>`;
        modal.classList.remove("hidden");
        try {
            const data = await fetchJson(`/api/records/root?session_id=${currentSessionId}&table=${encodeURIComponent(table)}`);
            const rows = data.rows || [];
            if (!rows.length) {
                body.innerHTML = `<p class="text-label-xs font-label-xs text-outline">No rows in ${escapeHtml(table)}.</p>`;
                return;
            }
            body.innerHTML = `<p class="text-label-xs font-label-xs text-outline mb-2">${rows.length} rows · click a row to expand its related records</p>` +
                rows.map((r) => recordNodeHtml(data.table, r, data.pk_cols || [])).join("");
        } catch (err) {
            body.innerHTML = `<p class="text-label-xs font-label-xs text-error">${escapeHtml(err.message)}</p>`;
        }
    }

    // ============================ Dashboard Builder ============================
    const THEMES = (window.Viz && window.Viz.THEMES) || { aurora: null };
    const THEME_NAMES = ["aurora", "ocean", "forest", "sunset", "mono"];
    let dashTheme = "aurora";

    function paletteFor(theme) {
        return (THEMES && THEMES[theme]) || (THEMES && THEMES.aurora) || null;
    }

    // Per-theme SURFACE styling (background, panel, border, accent) so the whole dashboard
    // changes look — not just the chart colors.
    const THEME_STYLES = {
        aurora: { bg: "#131013", panel: "#1c1b20", border: "rgba(208,188,255,0.22)", accent: "#d0bcff" },
        ocean:  { bg: "#0b1318", panel: "#12202a", border: "rgba(76,215,246,0.22)",  accent: "#4cd7f6" },
        forest: { bg: "#0b130f", panel: "#12221a", border: "rgba(52,211,153,0.22)",  accent: "#34d399" },
        sunset: { bg: "#181010", panel: "#241614", border: "rgba(251,146,60,0.25)",  accent: "#fb923c" },
        mono:   { bg: "#121214", panel: "#1d1d20", border: "rgba(203,195,215,0.20)", accent: "#cbc3d7" },
    };
    function dashStyle(theme) { return THEME_STYLES[theme] || THEME_STYLES.aurora; }

    // Apply the theme's surfaces to the modal, header and panel cards (live, no refetch).
    function applyDashboardTheme(theme) {
        const modal = document.getElementById("dash-modal");
        if (!modal) return;
        const s = dashStyle(theme);
        modal.style.backgroundColor = s.bg;
        modal.style.setProperty("--dash-accent", s.accent);
        const header = modal.querySelector(".dash-header");
        if (header) header.style.borderColor = s.border;
        modal.querySelectorAll(".dash-accent").forEach((el) => (el.style.color = s.accent));
        modal.querySelectorAll(".dash-card").forEach((c) => {
            c.style.backgroundColor = s.panel;
            c.style.borderColor = s.border;
        });
    }

    async function pinChart(msgId, chartType, btn) {
        const rec = msgRecords[msgId];
        if (!rec || !rec.sql) { alert("Nothing to pin."); return; }
        if (!currentSessionId) { alert("Connect to a database first."); return; }
        try {
            const res = await fetch("/api/dashboard/pin", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    session_id: currentSessionId,
                    title: rec.question || "Chart",
                    sql: rec.sql,
                    chart_type: chartType,
                }),
            });
            if (res.ok && btn) {
                const l = btn.querySelector(".pin-label");
                if (l) { l.textContent = "Pinned!"; setTimeout(() => (l.textContent = "Pin to Dashboard"), 1500); }
            }
        } catch (e) { alert("Pin failed."); }
    }

    function ensureDashboardModal() {
        if (document.getElementById("dash-modal")) return;
        const modal = document.createElement("div");
        modal.id = "dash-modal";
        modal.className = "hidden fixed inset-0 z-50 flex flex-col p-4";
        modal.style.backgroundColor = "#131315";  // opaque (themed by applyDashboardTheme)
        const themeOptions = THEME_NAMES.map((t) =>
            `<option value="${t}">${t[0].toUpperCase() + t.slice(1)}</option>`).join("");
        modal.innerHTML = `
        <div class="dash-header flex items-center justify-between gap-3 px-2 py-2 border-b border-white/10 mb-3 flex-wrap">
            <h3 class="font-headline-sm text-headline-sm text-on-surface flex items-center gap-2">
                <span class="dash-accent material-symbols-outlined text-[20px] text-primary">dashboard</span> Dashboard
            </h3>
            <div class="flex items-center gap-2 flex-1 min-w-[280px] max-w-[640px]">
                <input id="dash-prompt" type="text" class="flex-1 bg-surface-container-low border border-outline-variant rounded-lg px-3 py-1.5 text-body-md focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                    placeholder="Describe a dashboard, or recolor it (e.g. 'sales overview' / 'make it blue')" />
                <button id="dash-go" class="bg-primary/20 hover:bg-primary/30 text-primary text-label-xs font-label-xs px-3 py-1.5 rounded-lg whitespace-nowrap">Generate</button>
            </div>
            <div class="flex items-center gap-2">
                <label class="text-label-xs font-label-xs text-on-surface-variant">Theme</label>
                <select id="dash-theme" class="bg-surface-container-low border border-outline-variant rounded-lg px-2 py-1.5 text-label-xs focus:outline-none focus:border-primary">${themeOptions}</select>
                <button id="dash-clear" class="material-symbols-outlined text-on-surface-variant hover:text-error text-[18px]" title="Clear all panels">delete_sweep</button>
                <button id="dash-close" class="material-symbols-outlined text-on-surface-variant hover:text-primary text-[18px]" title="Close (Esc)">close</button>
            </div>
        </div>
        <div id="dash-status" class="text-label-xs font-label-xs text-outline px-2 mb-2 hidden"></div>
        <div id="dash-grid" class="flex-1 overflow-y-auto grid grid-cols-1 lg:grid-cols-2 gap-4 px-2 pb-4"></div>`;
        document.body.appendChild(modal);

        document.getElementById("dash-close").addEventListener("click", () => modal.classList.add("hidden"));
        document.addEventListener("keydown", (e) => { if (e.key === "Escape") modal.classList.add("hidden"); });
        document.getElementById("dash-go").addEventListener("click", runDashboardPrompt);
        document.getElementById("dash-prompt").addEventListener("keydown", (e) => {
            if (e.key === "Enter") { e.preventDefault(); runDashboardPrompt(); }
        });
        document.getElementById("dash-clear").addEventListener("click", async () => {
            if (!confirm("Remove all dashboard panels?")) return;
            await fetch(`/api/dashboard/clear?session_id=${currentSessionId}`, { method: "POST" });
            loadDashboard();
        });
        document.getElementById("dash-theme").addEventListener("change", async (e) => {
            dashTheme = e.target.value;
            await fetch("/api/dashboard/theme", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ session_id: currentSessionId, theme: dashTheme }),
            });
            applyDashboardTheme(dashTheme);
            renderDashboardPanels(window._dashPanels || []);  // recolor live
        });
        // Delegated delete on panels
        document.getElementById("dash-grid").addEventListener("click", async (e) => {
            const del = e.target.closest(".dash-del");
            if (!del) return;
            await fetch(`/api/dashboard/panel?session_id=${currentSessionId}&panel_id=${del.dataset.id}`, { method: "DELETE" });
            loadDashboard();
        });
    }

    function dashStatus(text) {
        const el = document.getElementById("dash-status");
        if (!el) return;
        if (!text) { el.classList.add("hidden"); return; }
        el.textContent = text;
        el.classList.remove("hidden");
    }

    async function openDashboard() {
        if (!currentSessionId) { alert("Connect to a database first."); return; }
        ensureDashboardModal();
        document.getElementById("dash-modal").classList.remove("hidden");
        loadDashboard();
    }

    async function loadDashboard() {
        try {
            const res = await fetch(`/api/dashboard?session_id=${currentSessionId}`);
            const data = await res.json();
            dashTheme = (data.settings && data.settings.theme) || "aurora";
            const sel = document.getElementById("dash-theme");
            if (sel) sel.value = dashTheme;
            applyDashboardTheme(dashTheme);
            renderDashboardPanels(data.panels || []);
        } catch (e) {
            dashStatus("Failed to load dashboard.");
        }
    }

    function renderDashboardPanels(panels) {
        window._dashPanels = panels;
        const grid = document.getElementById("dash-grid");
        if (!grid) return;
        if (!panels.length) {
            grid.innerHTML = `<div class="col-span-full text-center text-on-surface-variant py-16">
                <span class="material-symbols-outlined text-[40px] text-outline">dashboard_customize</span>
                <p class="mt-2">No panels yet. Pin a chart from chat, or type a request above (e.g. "top products and sales by month") to generate one.</p>
            </div>`;
            return;
        }
        const s = dashStyle(dashTheme);
        grid.innerHTML = panels.map((p) => `
            <div class="dash-card border rounded-xl p-3 flex flex-col" style="background-color:${s.panel};border-color:${s.border}">
                <div class="flex items-center justify-between gap-2 mb-2">
                    <span class="text-body-md text-on-surface font-semibold truncate" title="${escapeHtml(p.title)}">${escapeHtml(p.title)}</span>
                    <button type="button" class="dash-del material-symbols-outlined text-[16px] text-outline hover:text-error" data-id="${p.id}" title="Remove panel">close</button>
                </div>
                <div id="dash-chart-${p.id}" class="dash-chart" style="min-height:300px"></div>
            </div>`).join("");
        // Lazily fetch + render each panel's live data with the active theme palette.
        panels.forEach((p) => renderPanelChart(p.id));
    }

    async function renderPanelChart(panelId) {
        const el = document.getElementById(`dash-chart-${panelId}`);
        if (!el) return;
        el.innerHTML = `<p class="text-label-xs font-label-xs text-outline">Loading…</p>`;
        try {
            const res = await fetch(`/api/dashboard/panel-data?session_id=${currentSessionId}&panel_id=${panelId}`);
            const data = await res.json();
            if (!res.ok) { el.innerHTML = `<p class="text-label-xs text-error">${escapeHtml(data.error || "Failed")}</p>`; return; }
            el.innerHTML = "";
            const spec = Object.assign({}, data.chart, { palette: paletteFor(dashTheme), hide_table: true });
            const drew = window.Viz.render(el, data.rows || [], spec);
            if (!drew) el.innerHTML = `<p class="text-label-xs text-outline">No chart for this panel.</p>`;
        } catch (e) {
            el.innerHTML = `<p class="text-label-xs text-error">Failed to load panel.</p>`;
        }
    }

    async function runDashboardPrompt() {
        const input = document.getElementById("dash-prompt");
        const prompt = input.value.trim();
        if (!prompt) return;
        dashStatus("Working…");
        try {
            const res = await fetch("/api/dashboard/prompt", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ session_id: currentSessionId, prompt }),
            });
            const data = await res.json();
            if (!res.ok) { dashStatus("Error: " + (data.error || "failed")); return; }
            if (data.action === "theme") {
                dashTheme = data.theme;
                const sel = document.getElementById("dash-theme");
                if (sel) sel.value = dashTheme;
                applyDashboardTheme(dashTheme);
                renderDashboardPanels(window._dashPanels || []);
                dashStatus(`Theme changed to "${data.theme}".`);
            } else {
                input.value = "";
                renderDashboardPanels(data.panels || []);
                dashStatus(data.created ? `Added ${data.created} panel(s).` : "No logical charts could be built for that request.");
            }
            setTimeout(() => dashStatus(""), 2500);
        } catch (e) {
            dashStatus("Request failed.");
        }
    }

    document.getElementById("nav-dashboard").addEventListener("click", (e) => {
        e.preventDefault();
        openDashboard();
    });

    // ===================== Cross-table value locator =====================
    // Header search = "find any value across every table" (scales to large DBs).
    async function runLocate(value) {
        if (!currentSessionId) { alert("Connect to a database first."); return; }
        hideEmptyState();
        const id = "loc-" + Date.now();
        addLocateMessage(id, value);
        try {
            const res = await fetch(`/api/locate?session_id=${currentSessionId}&value=${encodeURIComponent(value)}`);
            const data = await res.json();
            if (!res.ok) { document.getElementById(`content-${id}`).innerHTML = `<p class="text-error text-sm">${escapeHtml(data.error || "Search failed")}</p>`; return; }
            renderLocateResults(document.getElementById(`content-${id}`), data);
            loadHistory();
        } catch (e) {
            const c = document.getElementById(`content-${id}`);
            if (c) c.innerHTML = `<p class="text-error text-sm">Search failed.</p>`;
        }
    }

    function addLocateMessage(id, value) {
        const html = `
        <div id="msg-${id}" class="flex gap-gutter">
            <div class="w-8 h-8 rounded-full bg-secondary/10 border border-secondary/30 flex items-center justify-center flex-shrink-0 mt-1">
                <span class="material-symbols-outlined text-secondary text-[18px]">travel_explore</span>
            </div>
            <div class="bg-surface-container-low/40 border border-white/10 rounded-2xl rounded-tl-sm p-5 max-w-[90%] w-full">
                <p class="text-on-surface font-semibold mb-1">Searching for "${escapeHtml(value)}" across all tables</p>
                <div id="content-${id}"><p class="text-label-xs font-label-xs text-outline">Searching…</p></div>
            </div>
        </div>`;
        chatHistory.insertAdjacentHTML("beforeend", html);
        scrollToBottom();
    }

    // Populate a content element with grouped locator results (used by header search + chat intent).
    function renderLocateResults(contentEl, data) {
        if (!contentEl) return;
        contentEl.innerHTML = "";
        const groups = data.groups || [];
        const head = document.createElement("p");
        head.className = "text-on-surface mb-3";
        head.textContent = groups.length
            ? `Found "${data.value}" in ${groups.length} table(s) — ${data.total_matches} matching row(s) (searched ${data.tables_searched} tables${data.truncated ? ", results truncated" : ""}).`
            : `No matches for "${data.value}" across ${data.tables_searched} tables.`;
        contentEl.appendChild(head);

        groups.forEach((g) => {
            const card = document.createElement("div");
            card.className = "border border-white/10 rounded-lg p-3 mb-3 bg-surface-container-low/30";
            const title = document.createElement("div");
            title.className = "flex items-center gap-2 mb-2 flex-wrap";
            title.innerHTML =
                `<span class="material-symbols-outlined text-[16px] text-secondary">table</span>` +
                `<span class="text-on-surface font-semibold">${escapeHtml(g.table)}</span>` +
                `<span class="text-label-xs font-label-xs text-outline">${g.rowcount} row(s)</span>` +
                (g.columns || []).map((c) =>
                    `<span class="text-label-xs font-label-xs bg-primary/15 text-primary px-1.5 py-0.5 rounded">${escapeHtml(c)}</span>`).join("");
            card.appendChild(title);
            if (g.rows && g.rows.length) card.appendChild(buildDataSection(g.rows, { title: g.table }));
            contentEl.appendChild(card);
        });
        scrollToBottom();
    }

    const _globalSearch = document.getElementById("global-search");
    if (_globalSearch) {
        _globalSearch.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
                e.preventDefault();
                const v = _globalSearch.value.trim();
                if (v) { runLocate(v); _globalSearch.value = ""; }
            }
        });
    }

    // --- Direct table data view (no LLM): clicking a table name dumps its rows in the chat ---
    async function openTableData(table) {
        if (!currentSessionId) { alert("Connect to a database first."); return; }
        hideEmptyState();
        const id = "tbl-" + Date.now();
        addDataMessage(id, table);  // shows a loading bubble immediately
        try {
            const data = await fetchJson(`/api/table/data?session_id=${currentSessionId}&table=${encodeURIComponent(table)}`);
            fillDataMessage(id, table, data.rows || [], data.query_id);
            loadHistory();  // direct views are logged too
        } catch (err) {
            fillDataMessage(id, table, null, null, err.message);
        }
    }

    function addDataMessage(id, table) {
        const html = `
        <div id="msg-${id}" class="flex gap-gutter">
            <div class="w-8 h-8 rounded-full bg-tertiary/10 border border-tertiary/30 flex items-center justify-center flex-shrink-0 mt-1">
                <span class="material-symbols-outlined text-tertiary text-[18px]">table</span>
            </div>
            <div class="bg-surface-container-low/40 border border-white/10 rounded-2xl rounded-tl-sm p-5 max-w-[90%] w-full space-y-stack-md">
                <div class="flex items-center justify-between gap-2 flex-wrap">
                    <p class="text-on-surface font-semibold">${escapeHtml(table)}</p>
                    <span class="text-label-xs font-label-xs text-tertiary flex items-center gap-1">
                        <span class="material-symbols-outlined text-[13px]">bolt</span>Direct table view — no AI used
                    </span>
                </div>
                <div id="content-${id}"><p class="text-label-xs font-label-xs text-outline">Loading data…</p></div>
            </div>
        </div>`;
        chatHistory.insertAdjacentHTML("beforeend", html);
        scrollToBottom();
    }

    function fillDataMessage(id, table, rows, queryId, errMsg) {
        const content = document.getElementById(`content-${id}`);
        if (!content) return;
        content.innerHTML = "";
        if (errMsg) {
            content.innerHTML = `<p class="text-label-xs font-label-xs text-error">${escapeHtml(errMsg)}</p>`;
            return;
        }
        if (!rows || !rows.length) {
            content.innerHTML = `<p class="text-label-xs font-label-xs text-outline">No rows in ${escapeHtml(table)}.</p>`;
            return;
        }
        content.appendChild(buildDataSection(rows, { title: table }));
        // Enable export (CSV/Excel via query_id, PDF via the record snapshot).
        msgRecords[id] = {
            question: `Table: ${table}`,
            sql: `SELECT * FROM ${table} LIMIT ${rows.length}`,
            answer: `Direct view of ${table} (${rows.length} rows)`,
            rows: rows,
            chartEl: null,
        };
        content.appendChild(buildExportToolbar(id, queryId));
        scrollToBottom();
    }

    // --- Query History panel ---
    async function loadHistory() {
        if (!currentSessionId) return;
        try {
            const res = await fetch(`/api/history?session_id=${currentSessionId}`);
            const data = await res.json();
            renderHistory(data.history || []);
        } catch (e) { /* non-fatal: panel just won't refresh */ }
    }

    function historyStatusDot(status) {
        const color = status === "completed" ? "bg-emerald-400"
            : status === "error" ? "bg-error"
            : status === "cancelled" ? "bg-amber-400"
            : "bg-outline";
        return `<span class="w-1.5 h-1.5 rounded-full ${color} flex-shrink-0"></span>`;
    }

    function formatHistoryTime(iso) {
        if (!iso) return "";
        try {
            return new Date(iso).toLocaleString([], {
                month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
            });
        } catch (e) { return ""; }
    }

    function renderHistory(items) {
        const list = document.getElementById("history-list");
        if (!list) return;
        if (!items.length) {
            list.innerHTML = `<p class="text-label-xs font-label-xs text-outline">No queries yet.</p>`;
            return;
        }
        list.innerHTML = items.map((it) => {
            const q = escapeHtml(it.question || "(no question)");
            const time = formatHistoryTime(it.timestamp);
            const rows = (it.rows_returned === null || it.rows_returned === undefined)
                ? "" : `${it.rows_returned} rows`;
            // Stash question + sql as attributes; clicking pre-fills the chat input.
            return `
            <button type="button" class="history-item w-full text-left rounded-lg px-2 py-1.5 hover:bg-white/5 transition-colors group"
                data-question="${q}" title="${q}">
                <div class="flex items-center gap-1.5">
                    ${historyStatusDot(it.status)}
                    <span class="text-body-md text-on-surface truncate flex-1 group-hover:text-primary">${q}</span>
                </div>
                <div class="flex items-center gap-2 mt-0.5 pl-3">
                    <span class="text-label-xs font-label-xs text-outline">${time}</span>
                    ${rows ? `<span class="text-label-xs font-label-xs text-outline">· ${rows}</span>` : ""}
                </div>
            </button>`;
        }).join("");
    }

    // Click a past query -> pre-fill the chat input so the user can re-run/edit it.
    document.getElementById("history-list").addEventListener("click", (e) => {
        const item = e.target.closest(".history-item");
        if (!item) return;
        chatInput.value = item.dataset.question || "";
        chatInput.focus();
        chatInput.selectionStart = chatInput.selectionEnd = chatInput.value.length;
    });
    document.getElementById("history-refresh").addEventListener("click", loadHistory);

    // --- Database Upload ---
    uploadZone.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", async (e) => {
        if (!e.target.files.length) return;
        const file = e.target.files[0];
        const formData = new FormData();
        formData.append("file", file);

        try {
            const res = await fetch("/api/upload-db", { method: "POST", body: formData });
            const data = await res.json();
            if (res.ok) {
                currentSessionId = data.session_id;
                setConnected(file.name);
                loadConnections();
            } else {
                alert("Error: " + data.error);
            }
        } catch (err) {
            alert("Upload failed.");
        }
    });

    // --- URL Connect ---
    connectUrlBtn.addEventListener("click", async () => {
        const url = urlInput.value.trim();
        if (!url) return;
        try {
            const res = await fetch("/api/connect-url", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ url })
            });
            const data = await res.json();
            if (res.ok) {
                currentSessionId = data.session_id;
                setConnected(data.name || "Server DB");
                loadConnections();
            } else {
                alert("Error: " + data.error);
            }
        } catch (err) {
            alert("Connection failed.");
        }
    });

    // --- Onboarding empty state ---
    // Each card guides the user to a real connection control instead of just
    // describing it. Server/path both feed the URL input (-> /api/connect-url).
    function flashUrlInput(placeholder) {
        if (placeholder) urlInput.placeholder = placeholder;
        urlInput.focus();
        urlInput.classList.add("ring-2", "ring-primary");
        setTimeout(() => urlInput.classList.remove("ring-2", "ring-primary"), 1200);
    }
    document.querySelectorAll(".onboard-card").forEach((card) => {
        card.addEventListener("click", () => {
            const kind = card.dataset.onboard;
            if (kind === "upload") {
                fileInput.click();
            } else if (kind === "server") {
                flashUrlInput("postgresql://user:pass@host:5432/dbname");
            } else if (kind === "path") {
                flashUrlInput("C:\\\\path\\\\to\\\\dump.sql  or  /data/app.sqlite");
            }
        });
    });
    function hideEmptyState() {
        const el = document.getElementById("empty-state");
        if (el) el.remove();
    }

    // Per-message data captured for building a proper PDF report (not a screenshot):
    // question + SQL + summary + rows + a reference to the rendered chart element.
    const msgRecords = {};

    // --- Chat Logic ---
    function addUserMessage(text) {
        hideEmptyState();
        const html = `
        <div class="flex gap-gutter justify-end">
            <div class="bg-surface-container-high border border-outline-variant/30 rounded-2xl rounded-tr-sm p-4 max-w-[80%] shadow-lg">
                <p class="text-on-surface">${escapeHtml(text)}</p>
            </div>
        </div>`;
        chatHistory.insertAdjacentHTML("beforeend", html);
        scrollToBottom();
    }

    function addAssistantMessage(id) {
        const html = `
        <div id="msg-${id}" class="flex gap-gutter">
            <div class="w-8 h-8 rounded-full bg-primary/10 border border-primary/30 flex items-center justify-center flex-shrink-0 mt-1">
                <span class="material-symbols-outlined text-primary text-[18px]">smart_toy</span>
            </div>
            <div class="bg-primary/5 border border-primary/20 rounded-2xl rounded-tl-sm p-5 max-w-[90%] shadow-[0_0_40px_rgba(139,92,246,0.03)] backdrop-blur-sm space-y-stack-md w-full">
                <p class="text-on-surface flex items-center gap-2" id="status-${id}">
                    <span class="inline-block w-1.5 h-1.5 rounded-full bg-primary animate-pulse"></span>
                    <span id="status-text-${id}">Thinking...</span>
                </p>
                <div id="skeleton-${id}">${skeletonHtml()}</div>
                <div id="content-${id}" class="space-y-4"></div>
            </div>
        </div>`;
        chatHistory.insertAdjacentHTML("beforeend", html);
        scrollToBottom();
    }

    // Animated placeholder shown while the LLM is generating SQL / running the query.
    // Mimics the eventual SQL block + result table so the layout doesn't jump.
    function skeletonHtml() {
        const bar = (w) => `<div class="h-3 ${w} rounded bg-white/10 skeleton-shimmer"></div>`;
        return `
        <div class="space-y-4 animate-pulse">
            <div class="rounded-lg border border-white/10 overflow-hidden bg-black/40">
                <div class="px-4 py-2 bg-white/5 border-b border-white/10">
                    ${bar("w-10")}
                </div>
                <div class="p-4 space-y-2">
                    ${bar("w-3/4")}
                    ${bar("w-1/2")}
                    ${bar("w-2/3")}
                </div>
            </div>
            <div class="rounded-lg border border-white/10 overflow-hidden bg-surface-container-low/50">
                <div class="px-4 py-2.5 bg-surface-container/50 border-b border-white/10 flex gap-4">
                    ${bar("w-20")}${bar("w-24")}${bar("w-16")}
                </div>
                <div class="p-4 space-y-3">
                    <div class="flex gap-4">${bar("w-24")}${bar("w-28")}${bar("w-16")}</div>
                    <div class="flex gap-4">${bar("w-20")}${bar("w-32")}${bar("w-20")}</div>
                    <div class="flex gap-4">${bar("w-28")}${bar("w-24")}${bar("w-14")}</div>
                </div>
            </div>
        </div>`;
    }

    // Once real content (SQL, result, confirm, or error) arrives, drop the placeholder.
    function removeSkeleton(id) {
        const el = document.getElementById(`skeleton-${id}`);
        if (el) el.remove();
    }

    function updateStatus(id, text) {
        const el = document.getElementById(`status-text-${id}`);
        if(el) el.textContent = text;
    }

    // Stop the pulsing dot and any skeleton — call when the message reaches a terminal state.
    function finishStatus(id) {
        removeSkeleton(id);
        const dot = document.querySelector(`#status-${id} .animate-pulse`);
        if (dot) dot.remove();
    }

    function appendSQL(id, sql) {
        removeSkeleton(id);
        if (msgRecords[id]) msgRecords[id].sql = sql;
        const contentEl = document.getElementById(`content-${id}`);
        // Stash the raw SQL on the dataset so the copy button reads it verbatim
        // (avoids HTML-escaping round-trips and quote-escaping issues in onclick).
        const html = `
        <div id="sql-${id}" class="bg-[#000000] rounded-lg border border-white/10 overflow-hidden font-code-sm text-code-sm">
            <div class="flex items-center justify-between px-4 py-2 bg-white/5 border-b border-white/10">
                <span class="text-label-xs font-label-xs text-outline">SQL</span>
                <button type="button" data-sql-id="${id}"
                    class="copy-sql-btn flex items-center gap-1 text-label-xs font-label-xs text-on-surface-variant hover:text-primary transition-colors active:scale-95"
                    title="Copy SQL to clipboard">
                    <span class="material-symbols-outlined text-[16px]">content_copy</span>
                    <span class="copy-sql-label">Copy</span>
                </button>
            </div>
            <div class="p-4 overflow-x-auto"><pre><code class="text-[#a5d6ff]">${escapeHtml(sql)}</code></pre></div>
        </div>`;
        contentEl.insertAdjacentHTML("beforeend", html);
        const btn = contentEl.querySelector(`#sql-${id} .copy-sql-btn`);
        if (btn) btn.dataset.sql = sql;
        scrollToBottom();
    }

    // Clipboard copy for SQL blocks. Delegated so it works for every message.
    // Falls back to a hidden textarea + execCommand when the async Clipboard API
    // is unavailable (insecure origin / older browsers).
    async function copyToClipboard(text) {
        try {
            if (navigator.clipboard && window.isSecureContext) {
                await navigator.clipboard.writeText(text);
                return true;
            }
        } catch (e) { /* fall through to legacy path */ }
        try {
            const ta = document.createElement("textarea");
            ta.value = text;
            ta.style.position = "fixed";
            ta.style.opacity = "0";
            document.body.appendChild(ta);
            ta.select();
            const ok = document.execCommand("copy");
            document.body.removeChild(ta);
            return ok;
        } catch (e) {
            return false;
        }
    }

    chatHistory.addEventListener("click", async (e) => {
        const btn = e.target.closest(".copy-sql-btn");
        if (!btn) return;
        const ok = await copyToClipboard(btn.dataset.sql || "");
        const label = btn.querySelector(".copy-sql-label");
        const icon = btn.querySelector(".material-symbols-outlined");
        if (label) label.textContent = ok ? "Copied!" : "Failed";
        if (icon) icon.textContent = ok ? "check" : "error";
        btn.classList.toggle("text-emerald-400", ok);
        setTimeout(() => {
            if (label) label.textContent = "Copy";
            if (icon) icon.textContent = "content_copy";
            btn.classList.remove("text-emerald-400");
        }, 1500);
    });

    // ----- Result data grid: Excel/CSV-like sheet view (+ simple table toggle) -----
    function cellText(v) {
        return v === null || v === undefined ? "" : String(v);
    }

    // A column is "numeric" if every non-empty value parses as a number (right-align it).
    function isNumericColumn(rows, key) {
        let sawValue = false;
        for (const r of rows) {
            const v = r[key];
            if (v === null || v === undefined || v === "") continue;
            sawValue = true;
            if (isNaN(Number(v))) return false;
        }
        return sawValue;
    }

    // Spreadsheet grid: row-number gutter, gridlines, sticky header + first column,
    // sortable column headers, bounded scroll on both axes.
    function sheetHtml(rows, keys, numeric, sortKey, sortDir, heightClass) {
        let h = `<div class="overflow-auto ${heightClass || "max-h-[440px]"} rounded-lg border border-white/10 bg-surface-container-low/30">
        <table class="border-separate border-spacing-0 text-code-sm font-code-sm w-max">
        <thead><tr>
            <th class="sticky top-0 left-0 z-30 bg-surface-container px-2 py-1.5 border-b border-r border-white/10 text-outline text-label-xs font-semibold">#</th>`;
        keys.forEach((k) => {
            const arrow = sortKey === k ? (sortDir === 1 ? "▲" : sortDir === -1 ? "▼" : "") : "";
            h += `<th class="sheet-th sticky top-0 z-20 bg-surface-container px-3 py-1.5 border-b border-r border-white/10 text-on-surface-variant text-label-xs font-semibold whitespace-nowrap cursor-pointer hover:bg-surface-container-high select-none" data-key="${escapeHtml(k)}" title="Sort by ${escapeHtml(k)}">
                <span class="inline-flex items-center gap-1">${escapeHtml(k)}<span class="text-primary w-2">${arrow}</span></span>
            </th>`;
        });
        h += `</tr></thead><tbody>`;
        rows.forEach((row, i) => {
            h += `<tr class="hover:bg-white/5">
                <td class="sticky left-0 z-10 bg-surface-container/95 px-2 py-1 border-b border-r border-white/10 text-outline text-right text-label-xs select-none">${i + 1}</td>`;
            keys.forEach((k) => {
                const txt = escapeHtml(cellText(row[k]));
                const align = numeric[k] ? "text-right" : "text-left";
                h += `<td class="px-3 py-1 border-b border-r border-white/10 text-on-surface ${align} whitespace-nowrap max-w-[360px] truncate" title="${txt}">${txt}</td>`;
            });
            h += `</tr>`;
        });
        return h + `</tbody></table></div>`;
    }

    // The original compact table, kept as the alternate view.
    function simpleTableHtml(rows, keys, heightClass) {
        let h = `<div class="rounded-lg border border-white/10 overflow-auto ${heightClass || "max-h-[440px]"} bg-surface-container-low/50">
        <table class="w-full text-left border-collapse">
        <thead class="bg-surface-container/50 border-b border-white/10"><tr>`;
        keys.forEach((k) => {
            h += `<th class="px-4 py-2 font-label-xs text-label-xs text-on-surface-variant font-semibold sticky top-0 bg-surface-container">${escapeHtml(k)}</th>`;
        });
        h += `</tr></thead><tbody class="divide-y divide-white/5">`;
        rows.forEach((row) => {
            h += `<tr class="hover:bg-white/5 transition-colors">`;
            keys.forEach((k) => {
                h += `<td class="px-4 py-2 text-on-surface text-sm">${escapeHtml(cellText(row[k]))}</td>`;
            });
            h += `</tr>`;
        });
        return h + `</tbody></table></div>`;
    }

    // Build the data viewer with a Sheet/Table toggle, click-to-sort, and (optionally) a
    // maximize button that re-opens the same grid full-screen.
    function buildDataSection(rows, opts) {
        opts = opts || {};
        const heightClass = opts.heightClass || "max-h-[440px]";
        const showMaximize = opts.showMaximize !== false;
        const title = opts.title || "Data";

        const wrap = document.createElement("div");
        wrap.className = "data-section space-y-1.5";
        const keys = Object.keys(rows[0]);
        const numeric = {};
        keys.forEach((k) => (numeric[k] = isNumericColumn(rows, k)));

        let mode = "sheet";       // default to the Excel-like grid
        let sortKey = null, sortDir = 0;  // 0 none, 1 asc, -1 desc

        const bar = document.createElement("div");
        bar.className = "flex items-center justify-between gap-2";
        const view = document.createElement("div");

        function sortedRows() {
            if (!sortKey || sortDir === 0) return rows;
            const copy = rows.slice();
            copy.sort((a, b) => {
                const x = a[sortKey], y = b[sortKey];
                if (x === y) return 0;
                if (x === null || x === undefined || x === "") return 1;
                if (y === null || y === undefined || y === "") return -1;
                const cmp = numeric[sortKey]
                    ? Number(x) - Number(y)
                    : String(x).localeCompare(String(y));
                return cmp * sortDir;
            });
            return copy;
        }

        function render() {
            const seg = (m, label) =>
                `<button data-mode="${m}" class="dv-toggle px-2.5 py-1 ${mode === m ? "bg-primary/20 text-primary" : "text-on-surface-variant hover:bg-white/5"}">${label}</button>`;
            const maximizeBtn = showMaximize
                ? `<button class="dv-maximize flex items-center gap-1 text-label-xs font-label-xs text-on-surface-variant hover:text-primary bg-white/5 hover:bg-white/10 px-2.5 py-1 rounded-lg transition-colors" title="Full screen">
                       <span class="material-symbols-outlined text-[15px]">fullscreen</span>Expand</button>`
                : "";
            bar.innerHTML = `
                <div class="flex items-center gap-2">
                    <div class="inline-flex rounded-lg border border-white/10 overflow-hidden text-label-xs font-label-xs">
                        ${seg("sheet", "Sheet")}${seg("table", "Table")}
                    </div>
                    <span class="text-label-xs font-label-xs text-outline">${rows.length} rows × ${keys.length} cols</span>
                </div>
                ${maximizeBtn}`;
            view.innerHTML = mode === "sheet"
                ? sheetHtml(sortedRows(), keys, numeric, sortKey, sortDir, heightClass)
                : simpleTableHtml(sortedRows(), keys, heightClass);
        }

        bar.addEventListener("click", (e) => {
            if (e.target.closest(".dv-maximize")) { openDataFullscreen(rows, title); return; }
            const t = e.target.closest(".dv-toggle");
            if (!t) return;
            mode = t.dataset.mode;
            render();
        });
        view.addEventListener("click", (e) => {
            const th = e.target.closest(".sheet-th");
            if (!th) return;
            const k = th.dataset.key;
            if (sortKey === k) {
                sortDir = sortDir === 1 ? -1 : sortDir === -1 ? 0 : 1;
                if (sortDir === 0) sortKey = null;
            } else {
                sortKey = k;
                sortDir = 1;
            }
            render();
        });

        render();
        wrap.appendChild(bar);
        wrap.appendChild(view);
        return wrap;
    }

    // Full-screen data viewer: a fresh grid (own sort/toggle state) sized to fill the window.
    function ensureDataModal() {
        if (document.getElementById("data-modal")) return;
        const modal = document.createElement("div");
        modal.id = "data-modal";
        modal.className = "hidden fixed inset-0 z-50 bg-background/95 backdrop-blur-sm flex flex-col p-4";
        modal.innerHTML = `
        <div class="flex items-center justify-between px-2 py-2 border-b border-white/10 mb-3">
            <h3 id="data-modal-title" class="font-headline-sm text-headline-sm text-on-surface flex items-center gap-2">
                <span class="material-symbols-outlined text-[18px] text-primary">table_view</span> Data
            </h3>
            <button id="data-modal-close" class="material-symbols-outlined text-on-surface-variant hover:text-primary transition-colors" title="Close (Esc)">close</button>
        </div>
        <div id="data-modal-body" class="flex-1 overflow-hidden px-2"></div>`;
        document.body.appendChild(modal);
        document.getElementById("data-modal-close").addEventListener("click", () => modal.classList.add("hidden"));
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape") modal.classList.add("hidden");
        });
    }

    function openDataFullscreen(rows, title) {
        ensureDataModal();
        const modal = document.getElementById("data-modal");
        document.getElementById("data-modal-title").innerHTML =
            `<span class="material-symbols-outlined text-[18px] text-primary">table_view</span> ${escapeHtml(title || "Data")}`;
        const body = document.getElementById("data-modal-body");
        body.innerHTML = "";
        // No nested maximize; let the grid fill the available height.
        body.appendChild(buildDataSection(rows, {
            heightClass: "max-h-[calc(100vh-140px)]",
            showMaximize: false,
            title: title,
        }));
        modal.classList.remove("hidden");
    }

    function appendResult(id, rows, answer, chart, queryId) {
        finishStatus(id);
        const contentEl = document.getElementById(`content-${id}`);
        updateStatus(id, answer || "Completed.");

        // Dynamic visualization (chart/KPI) rendered above the data table.
        let vizDrew = false;
        let vizEl = null;
        if (chart && window.Viz && rows && rows.length > 0) {
            vizEl = document.createElement("div");
            contentEl.appendChild(vizEl);
            try { vizDrew = window.Viz.render(vizEl, rows, chart); } catch (e) { /* table still shows below */ }
        }

        // Remember everything needed to build the PDF report later.
        if (msgRecords[id]) {
            msgRecords[id].rows = rows || [];
            msgRecords[id].answer = answer || "";
            msgRecords[id].chartEl = vizDrew ? vizEl : null;
        }

        // Offer to pin this chart to the dashboard (only when a real chart was drawn).
        if (vizDrew && chart && chart.type && rows && rows.length && msgRecords[id] && msgRecords[id].sql) {
            const pinBar = document.createElement("div");
            pinBar.className = "flex justify-end";
            const pinBtn = document.createElement("button");
            pinBtn.type = "button";
            pinBtn.className = "flex items-center gap-1 text-label-xs font-label-xs text-on-surface-variant hover:text-primary bg-white/5 hover:bg-white/10 px-2.5 py-1 rounded-lg transition-colors";
            pinBtn.innerHTML = `<span class="material-symbols-outlined text-[15px]">push_pin</span><span class="pin-label">Pin to Dashboard</span>`;
            pinBtn.addEventListener("click", () => pinChart(id, chart.type, pinBtn));
            pinBar.appendChild(pinBtn);
            contentEl.appendChild(pinBar);
        }

        // Chart-only mode: user asked for a chart/graph and we drew one -> hide SQL + table.
        const chartOnly = !!(chart && chart.hide_table && vizDrew);
        if (chartOnly) {
            const sqlEl = document.getElementById(`sql-${id}`);
            if (sqlEl) sqlEl.style.display = "none";
        }

        if (!chartOnly && rows && rows.length > 0) {
            contentEl.appendChild(buildDataSection(rows, { title: "Query result" }));
        }

        // Export toolbar: CSV/Excel (server, needs the logged query_id) + PDF (client-side).
        if (rows && rows.length > 0) {
            contentEl.appendChild(buildExportToolbar(id, queryId));
        }
        scrollToBottom();
    }

    // Build the CSV / Excel / PDF export controls for a result.
    function buildExportToolbar(msgId, queryId) {
        const toolbar = document.createElement("div");
        toolbar.className = "export-toolbar flex items-center gap-2 pt-1 flex-wrap";
        const btn = "flex items-center gap-1 text-label-xs font-label-xs text-on-surface-variant " +
            "hover:text-primary bg-white/5 hover:bg-white/10 px-2.5 py-1 rounded-lg transition-colors";
        let serverBtns = "";
        if (queryId !== undefined && queryId !== null && currentSessionId) {
            const sid = encodeURIComponent(currentSessionId);
            serverBtns = `
            <a href="/api/export?session_id=${sid}&query_id=${queryId}&format=csv" class="${btn}" download>
                <span class="material-symbols-outlined text-[15px]">table_view</span>CSV
            </a>
            <a href="/api/export?session_id=${sid}&query_id=${queryId}&format=xlsx" class="${btn}" download>
                <span class="material-symbols-outlined text-[15px]">grid_on</span>Excel
            </a>`;
        }
        toolbar.innerHTML = `
            <span class="text-label-xs font-label-xs text-outline mr-1">Export:</span>
            ${serverBtns}
            <button type="button" class="${btn} export-pdf-btn" data-msgid="${msgId}">
                <span class="material-symbols-outlined text-[15px]">picture_as_pdf</span>
                <span class="exp-label">PDF</span>
            </button>`;
        return toolbar;
    }

    // ----- PDF report builder (structured document, NOT a screenshot) -----
    const PDF = { margin: 14, line: 5, gray: [110, 110, 110], dark: [33, 33, 35], accent: [109, 59, 215] };

    // Move down the page, adding a new page first if `needed` mm wouldn't fit.
    function pdfEnsure(doc, y, needed) {
        const pageH = doc.internal.pageSize.getHeight();
        if (y + needed > pageH - PDF.margin) { doc.addPage(); return PDF.margin; }
        return y;
    }

    function pdfHeading(doc, title, y) {
        y = pdfEnsure(doc, y + 3, 10);
        doc.setFont("helvetica", "bold"); doc.setFontSize(11); doc.setTextColor(...PDF.accent);
        doc.text(title, PDF.margin, y);
        doc.setDrawColor(225, 225, 225);
        doc.line(PDF.margin, y + 1.5, doc.internal.pageSize.getWidth() - PDF.margin, y + 1.5);
        return y + 6;
    }

    // Wrapped paragraph; `mono` renders SQL/code in Courier on a light panel.
    function pdfParagraph(doc, text, y, mono) {
        const pageW = doc.internal.pageSize.getWidth();
        const maxW = pageW - PDF.margin * 2;
        doc.setFont(mono ? "courier" : "helvetica", "normal");
        doc.setFontSize(mono ? 9 : 10);
        doc.setTextColor(...PDF.dark);
        const lines = doc.splitTextToSize(text || "(none)", maxW - (mono ? 6 : 0));
        const lh = mono ? 4.6 : 5;
        for (const ln of lines) {
            y = pdfEnsure(doc, y, lh + (mono ? 2 : 0));
            if (mono) {
                doc.setFillColor(244, 244, 246);
                doc.rect(PDF.margin, y - 3.4, maxW, lh + 0.8, "F");
                doc.text(ln, PDF.margin + 3, y);
            } else {
                doc.text(ln, PDF.margin, y);
            }
            y += lh;
        }
        return y + 3;
    }

    // Snapshot just the chart element (a chart is inherently an image) on the app's dark bg.
    async function captureChart(el) {
        if (!window.html2canvas || !el) return null;
        try {
            const canvas = await html2canvas(el, { backgroundColor: "#131315", scale: 2, useCORS: true });
            return canvas.toDataURL("image/png");
        } catch (e) { return null; }
    }

    function pdfCell(v) {
        if (v === null || v === undefined) return "";
        return typeof v === "object" ? JSON.stringify(v) : String(v);
    }

    // Build a proper PDF report: header, question, SQL, summary, chart figure, data table.
    async function exportPdf(msgId, triggerBtn) {
        const rec = msgRecords[msgId];
        if (!rec) return;
        if (!window.jspdf || !window.jspdf.jsPDF) {
            alert("PDF library failed to load. Check your connection and retry.");
            return;
        }
        const label = triggerBtn && triggerBtn.querySelector(".exp-label");
        if (label) label.textContent = "Generating…";
        try {
            const { jsPDF } = window.jspdf;
            const doc = new jsPDF("p", "mm", "a4");
            const pageW = doc.internal.pageSize.getWidth();

            // Header band
            doc.setFillColor(...PDF.accent);
            doc.rect(0, 0, pageW, 18, "F");
            doc.setTextColor(255, 255, 255);
            doc.setFont("helvetica", "bold"); doc.setFontSize(14);
            doc.text("NexusDB — Query Report", PDF.margin, 11);
            doc.setFont("helvetica", "normal"); doc.setFontSize(8);
            doc.text(new Date().toLocaleString(), pageW - PDF.margin, 11, { align: "right" });
            let y = 26;

            // Sections
            y = pdfHeading(doc, "Question", y);
            y = pdfParagraph(doc, rec.question, y);

            y = pdfHeading(doc, "Generated SQL", y);
            y = pdfParagraph(doc, rec.sql, y, true);

            if (rec.answer) {
                y = pdfHeading(doc, "Summary", y);
                y = pdfParagraph(doc, rec.answer, y);
            }

            // Chart figure (embedded image of just the chart)
            const chartImg = await captureChart(rec.chartEl);
            if (chartImg) {
                y = pdfHeading(doc, "Chart", y);
                const props = doc.getImageProperties(chartImg);
                const imgW = pageW - PDF.margin * 2;
                const imgH = (props.height * imgW) / props.width;
                y = pdfEnsure(doc, y, imgH);
                doc.addImage(chartImg, "PNG", PDF.margin, y, imgW, imgH);
                y += imgH + 4;
            }

            // Data table (real, typeset, auto-paginated)
            if (rec.rows && rec.rows.length) {
                y = pdfHeading(doc, `Data (${rec.rows.length} rows)`, y);
                const cols = Object.keys(rec.rows[0]);
                doc.autoTable({
                    startY: y,
                    head: [cols],
                    body: rec.rows.map((r) => cols.map((c) => pdfCell(r[c]))),
                    margin: { left: PDF.margin, right: PDF.margin },
                    styles: { fontSize: 8, cellPadding: 1.5, overflow: "linebreak", textColor: PDF.dark },
                    headStyles: { fillColor: PDF.accent, textColor: 255, fontStyle: "bold" },
                    alternateRowStyles: { fillColor: [246, 244, 250] },
                });
            }

            // Footer page numbers
            const pages = doc.internal.getNumberOfPages();
            for (let i = 1; i <= pages; i++) {
                doc.setPage(i);
                doc.setFontSize(8); doc.setTextColor(...PDF.gray);
                doc.text(`Page ${i} of ${pages}`, pageW - PDF.margin,
                    doc.internal.pageSize.getHeight() - 6, { align: "right" });
            }

            doc.save(`nexusdb_report_${msgId}.pdf`);
        } catch (e) {
            alert("Failed to generate PDF report.");
        } finally {
            if (label) label.textContent = "PDF";
        }
    }

    chatHistory.addEventListener("click", (e) => {
        const b = e.target.closest(".export-pdf-btn");
        if (b) exportPdf(b.dataset.msgid, b);
    });

    // Rich error card with a "Retry with different phrasing" recovery action.
    function showError(id, question, errorMsg) {
        finishStatus(id);
        updateStatus(id, "Query failed");
        const contentEl = document.getElementById(`content-${id}`);
        if (!contentEl) return;
        const html = `
        <div class="bg-error-container/20 border border-error/40 rounded-lg p-4">
            <div class="flex items-start gap-2 mb-3">
                <span class="material-symbols-outlined text-error text-[18px] mt-0.5">error</span>
                <p class="text-error text-sm flex-1">${escapeHtml(errorMsg || "Something went wrong.")}</p>
            </div>
            <button type="button" class="retry-rephrase-btn flex items-center gap-1.5 bg-primary/15 hover:bg-primary/25 text-primary text-sm px-3 py-1.5 rounded-lg transition-colors active:scale-95 disabled:opacity-60">
                <span class="material-symbols-outlined text-[16px]">refresh</span>
                <span class="retry-label">Retry with different phrasing</span>
            </button>
        </div>`;
        contentEl.insertAdjacentHTML("beforeend", html);
        const retryBtns = contentEl.querySelectorAll(".retry-rephrase-btn");
        const btn = retryBtns[retryBtns.length - 1];
        if (btn) btn.dataset.question = question || "";
        scrollToBottom();
    }

    // Ask the backend to rephrase the failed question, then pre-fill the input.
    chatHistory.addEventListener("click", async (e) => {
        const btn = e.target.closest(".retry-rephrase-btn");
        if (!btn) return;
        const question = btn.dataset.question || "";
        const label = btn.querySelector(".retry-label");
        const icon = btn.querySelector(".material-symbols-outlined");
        if (label) label.textContent = "Rephrasing…";
        if (icon) icon.classList.add("animate-spin");
        btn.disabled = true;

        let rephrased = question;
        try {
            if (currentSessionId) {
                const res = await fetch("/api/rephrase", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ question, session_id: currentSessionId })
                });
                const data = await res.json();
                if (res.ok && data.rephrased) rephrased = data.rephrased;
            }
        } catch (err) { /* fall back to the original question */ }

        chatInput.value = rephrased;
        chatInput.focus();
        chatInput.selectionStart = chatInput.selectionEnd = chatInput.value.length;
        if (icon) icon.classList.remove("animate-spin");
        if (label) label.textContent = "Retry with different phrasing";
        btn.disabled = false;
    });

    function addConfirmPrompt(id, payload) {
        finishStatus(id);
        const contentEl = document.getElementById(`content-${id}`);
        updateStatus(id, "Requires Confirmation");
        const html = `
        <div class="bg-error-container/20 border border-error/50 rounded-lg p-4 mt-2">
            <p class="text-error font-bold mb-2">${escapeHtml(payload.message)}</p>
            <div class="bg-black/50 p-2 rounded mb-4 text-xs font-mono text-error/80">${escapeHtml(payload.sql)}</div>
            <div class="flex gap-2" id="confirm-actions-${id}">
                <button class="bg-primary text-white px-4 py-1.5 rounded-lg text-sm" onclick="handleConfirm('${payload.thread_id}', true, '${id}')">Confirm</button>
                <button class="bg-surface-variant text-on-surface px-4 py-1.5 rounded-lg text-sm" onclick="handleConfirm('${payload.thread_id}', false, '${id}')">Cancel</button>
            </div>
        </div>`;
        contentEl.insertAdjacentHTML("beforeend", html);
        scrollToBottom();
    }

    window.handleConfirm = async function(thread_id, approve, msgId) {
        document.getElementById(`confirm-actions-${msgId}`).style.display = "none";
        try {
            const res = await fetch(`/api/chat/confirm?thread_id=${thread_id}&approve=${approve}&session_id=${currentSessionId}`, { method: "POST" });
            const data = await res.json();
            if (data.status === "cancelled") {
                updateStatus(msgId, "Operation cancelled.");
            } else if (data.status === "completed") {
                appendResult(msgId, data.rows, data.answer, data.chart, data.query_id);
            } else {
                updateStatus(msgId, "Error: " + data.error);
            }
        } catch(e) {
            updateStatus(msgId, "Error processing confirmation.");
        }
        loadHistory();  // a confirmed/cancelled write is now in history
    }

    async function sendChat() {
        const text = chatInput.value.trim();
        if (!text) return;
        if (!currentSessionId) {
            alert("Please connect to a database first.");
            return;
        }

        chatInput.value = "";
        lastQuestion = text;  // remembered so ↑ in an empty input can recall it
        addUserMessage(text);

        const msgId = Date.now().toString();
        msgRecords[msgId] = { question: text, sql: "", answer: "", rows: [], chartEl: null };
        addAssistantMessage(msgId);

        try {
            const response = await fetch(`/api/chat/stream?question=${encodeURIComponent(text)}&session_id=${currentSessionId}`);
            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            
            let buffer = "";
            
            while (true) {
                const { done, value } = await reader.read();
                if (done) break;
                
                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split("\n\n");
                buffer = lines.pop(); // keep the last incomplete chunk in buffer
                
                for (let chunk of lines) {
                    if (chunk.startsWith("event: ")) {
                        const parts = chunk.split("\ndata: ");
                        if (parts.length === 2) {
                            const eventType = parts[0].replace("event: ", "");
                            const data = JSON.parse(parts[1]);
                            
                            if (eventType === "status") {
                                updateStatus(msgId, data.message);
                            } else if (eventType === "sql") {
                                appendSQL(msgId, data.sql);
                            } else if (eventType === "result") {
                                appendResult(msgId, data.rows, data.answer, data.chart, data.query_id);
                            } else if (eventType === "confirm") {
                                addConfirmPrompt(msgId, data);
                            } else if (eventType === "locate") {
                                finishStatus(msgId);
                                updateStatus(msgId, `Searched ${data.tables_searched} tables`);
                                renderLocateResults(document.getElementById(`content-${msgId}`), data);
                            } else if (eventType === "error") {
                                showError(msgId, text, data.error);
                            }
                        }
                    }
                }
            }
        } catch (err) {
            showError(msgId, text, "Failed to connect to server.");
        }
        loadHistory();  // reflect the query (completed or failed) in the History panel
    }

    sendBtn.addEventListener("click", sendChat);
    const isSuggestOpen = () => !suggestBox.classList.contains("hidden") && suggestItems.length > 0;

    chatInput.addEventListener("keydown", (e) => {
        const open = isSuggestOpen();
        if (e.key === "Escape" && open) { e.preventDefault(); hideSuggestBox(); return; }
        if (e.key === "ArrowDown") {
            if (!open) { showSuggestBox(); if (!isSuggestOpen()) return; }
            e.preventDefault();
            suggestActive = (suggestActive + 1) % suggestItems.length;
            highlightSuggest();
            return;
        }
        if (e.key === "ArrowUp") {
            // Navigate suggestions, unless we're at the top of an empty input -> recall last question.
            if (open && !(chatInput.value === "" && suggestActive <= 0 && lastQuestion)) {
                e.preventDefault();
                suggestActive = (suggestActive - 1 + suggestItems.length) % suggestItems.length;
                highlightSuggest();
                return;
            }
            if (chatInput.value === "" && lastQuestion) {
                e.preventDefault();
                hideSuggestBox();
                chatInput.value = lastQuestion;  // shell-style recall
                chatInput.selectionStart = chatInput.selectionEnd = chatInput.value.length;
                return;
            }
        }
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            if (open && suggestActive >= 0) { acceptSuggest(suggestItems[suggestActive]); return; }
            hideSuggestBox();
            sendChat();
        }
    });

    // --- Global keyboard shortcuts ---
    //   Ctrl/Cmd+K → focus the header search
    //   Ctrl/Cmd+/ → focus the chat input
    const globalSearch = document.getElementById("global-search");
    document.addEventListener("keydown", (e) => {
        if (!(e.ctrlKey || e.metaKey)) return;
        if (e.key === "k" || e.key === "K") {
            e.preventDefault();
            if (globalSearch) globalSearch.focus();
        } else if (e.key === "/") {
            e.preventDefault();
            chatInput.focus();
        }
    });

    function scrollToBottom() {
        chatHistory.parentElement.scrollTop = chatHistory.parentElement.scrollHeight;
    }

    function escapeHtml(unsafe) {
        return (unsafe||"").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#039;");
    }
});
