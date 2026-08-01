const CATEGORIES = ["billing", "technical", "refund", "spam", "other"];
const PRIORITIES = ["low", "medium", "high"];
const content = document.getElementById("content");

function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (character) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[character]);
}

function options(values, selected) {
    return values
        .map((value) => `<option value="${value}"${value === selected ? " selected" : ""}>${value}</option>`)
        .join("");
}

function ticketCard(ticket) {
    return `
        <article class="card" data-ticket="${ticket.id}">
            <div class="ticket-head">
                <span class="ticket-id">#${ticket.id}</span>
                <h3 class="subject">${escapeHtml(ticket.subject)}</h3>
                <span class="tag ai">AI: ${ticket.ai_category}</span>
                <span class="tag ${ticket.ai_priority}">${ticket.ai_priority}</span>
                <span class="tag">confidence ${ticket.confidence.toFixed(2)}</span>
            </div>
            <p class="body-text">${escapeHtml(ticket.body)}</p>
            <div class="reasoning">
                <strong>Model reasoning</strong>${escapeHtml(ticket.reasoning)}
            </div>
            <div class="decision">
                <div>
                    <label for="category-${ticket.id}">Category</label>
                    <select id="category-${ticket.id}">${options(CATEGORIES, ticket.ai_category)}</select>
                </div>
                <div>
                    <label for="priority-${ticket.id}">Priority</label>
                    <select id="priority-${ticket.id}">${options(PRIORITIES, ticket.ai_priority)}</select>
                </div>
                <button type="button" data-approve="${ticket.id}">Approve and resume</button>
                <span class="hint">Resumes the paused n8n execution</span>
            </div>
        </article>`;
}

function renderError(message) {
    const banner = document.createElement("div");
    banner.className = "error";
    banner.textContent = message;
    content.prepend(banner);
}

async function approve(ticketId, button) {
    button.disabled = true;
    button.textContent = "Resuming…";
    const payload = {
        category: document.getElementById(`category-${ticketId}`).value,
        priority: document.getElementById(`priority-${ticketId}`).value,
    };
    try {
        const response = await fetch(`/api/approvals/${ticketId}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        if (!response.ok) {
            const detail = await response.json().catch(() => ({}));
            throw new Error(detail.detail || `request failed with ${response.status}`);
        }
    } catch (error) {
        button.disabled = false;
        button.textContent = "Approve and resume";
        renderError(`Ticket #${ticketId}: ${error.message}`);
        return;
    }
    await load({ force: true });
}

let renderedSignature = null;

async function load({ force = false } = {}) {
    let pending;
    try {
        const response = await fetch("/api/approvals");
        pending = (await response.json()).pending;
    } catch (error) {
        content.innerHTML = "";
        renderedSignature = null;
        renderError(`Could not load approvals: ${error.message}`);
        return;
    }

    document.getElementById("count").textContent = pending.length ? ` · ${pending.length} waiting` : "";

    const signature = pending.map((ticket) => ticket.id).join(",");
    if (!force && signature === renderedSignature) {
        return;
    }
    renderedSignature = signature;

    if (pending.length === 0) {
        content.innerHTML = `
            <div class="empty">
                <strong>Nothing waiting for review</strong>
                Every ticket so far was classified confidently enough to route automatically.
            </div>`;
        return;
    }

    content.innerHTML = pending.map(ticketCard).join("");
    content.querySelectorAll("[data-approve]").forEach((button) => {
        button.addEventListener("click", () => approve(button.dataset.approve, button));
    });
}

load({ force: true });
setInterval(load, 4000);
