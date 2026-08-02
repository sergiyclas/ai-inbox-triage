const content = document.getElementById("content");

function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (character) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[character]);
}

function tile(label, value) {
    return `<div class="tile"><div class="value">${value}</div><p class="label">${label}</p></div>`;
}

function chart(entries, modifierFor = () => "") {
    if (entries.length === 0) {
        return `<p class="body-text">No data yet.</p>`;
    }
    const peak = Math.max(...entries.map(([, count]) => count));
    return entries
        .map(([name, count]) => `
            <div class="chart-row">
                <span>${escapeHtml(name)}</span>
                <div class="track">
                    <div class="fill ${modifierFor(name)}" style="width: ${(count / peak) * 100}%"></div>
                </div>
                <span class="count">${count}</span>
            </div>`)
        .join("");
}

function policyRows(policy) {
    return policy.rules
        .map((rule) => `
            <div class="chart-row policy-row">
                <span>${escapeHtml(rule.category === "*" ? "anything else" : rule.category)}</span>
                <span class="tag ${rule.mode === "always_human" ? "medium" : rule.mode === "auto" ? "ai" : ""}">${escapeHtml(rule.mode.replace(/_/g, " "))}</span>
            </div>`)
        .join("");
}

function recentRows(recent) {
    if (recent.length === 0) {
        return `<tr><td colspan="5">Nothing yet.</td></tr>`;
    }
    return recent
        .map((email) => {
            const outcome = email.final_action || (email.status === "pending" ? "waiting" : email.status);
            const decider = email.resolved_by === "human" ? "you" : email.resolved_by === "ai" ? "auto" : "–";
            return `
                <tr>
                    <td class="num">#${email.id}</td>
                    <td>
                        ${escapeHtml(email.subject)}
                        <div class="muted">${escapeHtml(email.summary || email.sender)}</div>
                    </td>
                    <td><span class="tag">${escapeHtml(email.category || email.prefilter || "unsorted")}</span></td>
                    <td><span class="tag ${outcome === "sent" ? "ai" : outcome === "waiting" ? "medium" : ""}">${escapeHtml(outcome)}</span></td>
                    <td><span class="tag">${decider}</span></td>
                </tr>`;
        })
        .join("");
}

async function load() {
    let data;
    try {
        data = await (await fetch("/api/overview")).json();
    } catch (error) {
        content.innerHTML = `<div class="error">Could not load the mailbox: ${escapeHtml(error.message)}</div>`;
        return;
    }

    const summary = data.summary;
    const policy = data.policy;
    content.innerHTML = `
        <div class="tiles">
            ${tile("Messages seen", summary.total)}
            ${tile("Handled without you", summary.handled_automatically)}
            ${tile("Waiting for you", summary.pending)}
            ${tile("Need a reply", summary.needs_reply)}
        </div>
        <div class="split">
            <section class="card">
                <h2>What arrived</h2>
                ${chart(Object.entries(summary.by_category))}
                <h2 style="margin-top:22px">What happened to it</h2>
                ${chart(Object.entries(summary.by_action), (name) => (name === "sent" ? "human" : ""))}
            </section>
            <section class="card">
                <h2>Who decides what</h2>
                ${policyRows(policy)}
                <p class="body-text" style="margin-top:16px">
                    Sending on the service's own initiative is
                    <strong>${policy.auto_send_enabled ? "on" : "off"}</strong>,
                    the confidence threshold is <strong>${policy.confidence_threshold}</strong>,
                    and ${policy.never_auto_send_patterns} patterns force a review whatever the model thinks.
                    ${summary.skipped_by_headers} messages were filed from their headers alone,
                    without asking the model.
                </p>
            </section>
        </div>
        <section class="card">
            <h2>Latest messages</h2>
            <table>
                <thead>
                    <tr><th>Id</th><th>Message</th><th>Category</th><th>Outcome</th><th>Decided by</th></tr>
                </thead>
                <tbody>${recentRows(data.recent)}</tbody>
            </table>
        </section>`;
}

load();
setInterval(load, 5000);
