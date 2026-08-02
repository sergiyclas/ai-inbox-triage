const content = document.getElementById("content");
const counter = document.getElementById("count");
let renderedSignature = null;

function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (character) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[character]);
}

function card(email) {
    const draft = email.draft_reply || "";
    return `
        <article class="card" data-email="${email.id}">
            <div class="ticket-head">
                <span class="ticket-id">#${email.id}</span>
                <h3 class="subject">${escapeHtml(email.subject)}</h3>
                <span class="tag">${escapeHtml(email.category ?? "unsorted")}</span>
                <span class="tag ${email.urgency === "now" ? "high" : email.urgency === "today" ? "medium" : "low"}">${escapeHtml(email.urgency ?? "none")}</span>
                <span class="tag">confidence ${(email.confidence ?? 0).toFixed(2)}</span>
            </div>
            <p class="body-text">
                From <strong>${escapeHtml(email.sender_name || email.sender)}</strong>
                &lt;${escapeHtml(email.sender)}&gt;
            </p>
            <div class="reasoning">
                <strong>Summary</strong>${escapeHtml(email.summary)}
            </div>
            <div class="reasoning held">
                <strong>Held back because</strong>${escapeHtml(email.decision_reason)}
            </div>
            ${draft ? `
            <label for="draft-${email.id}">Draft reply – edit before sending</label>
            <textarea id="draft-${email.id}" rows="9">${escapeHtml(draft)}</textarea>` : `
            <p class="body-text"><em>No draft: the model could not answer this one on its own.</em></p>`}
            <div class="decision">
                ${draft ? `<button type="button" data-verdict="send" data-email="${email.id}">Send reply</button>
                <button type="button" class="secondary" data-verdict="draft" data-email="${email.id}">Save to Drafts</button>` : ""}
                <button type="button" class="ghost" data-verdict="skip" data-email="${email.id}">Nothing to send</button>
                <span class="hint">Resumes the paused n8n run</span>
            </div>
        </article>`;
}

function renderError(message) {
    const banner = document.createElement("div");
    banner.className = "error";
    banner.textContent = message;
    content.prepend(banner);
}

async function decide(emailId, verdict, button) {
    const buttons = content.querySelectorAll(`[data-email="${emailId}"][data-verdict]`);
    buttons.forEach((element) => { element.disabled = true; });
    button.textContent = "Working…";
    const textarea = document.getElementById(`draft-${emailId}`);

    try {
        const response = await fetch(`/api/approvals/${emailId}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ verdict, reply: textarea ? textarea.value : null }),
        });
        if (!response.ok) {
            const detail = await response.json().catch(() => ({}));
            throw new Error(detail.detail || `request failed with ${response.status}`);
        }
    } catch (error) {
        buttons.forEach((element) => { element.disabled = false; });
        renderError(`Email #${emailId}: ${error.message}`);
        return;
    }
    await load({ force: true });
}

async function load({ force = false } = {}) {
    let pending;
    try {
        pending = (await (await fetch("/api/approvals")).json()).pending;
    } catch (error) {
        content.innerHTML = "";
        renderedSignature = null;
        renderError(`Could not load the queue: ${error.message}`);
        return;
    }

    counter.textContent = pending.length ? ` · ${pending.length}` : "";
    const signature = pending.map((email) => email.id).join(",");
    if (!force && signature === renderedSignature) {
        return;
    }
    renderedSignature = signature;

    if (pending.length === 0) {
        content.innerHTML = `
            <div class="empty">
                <strong>Nothing waiting</strong>
                Everything that arrived was handled by the policy on its own.
            </div>`;
        return;
    }

    content.innerHTML = pending.map(card).join("");
    content.querySelectorAll("[data-verdict]").forEach((button) => {
        button.addEventListener("click", () =>
            decide(button.dataset.email, button.dataset.verdict, button));
    });
}

load({ force: true });
setInterval(load, 4000);
