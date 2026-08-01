const content = document.getElementById("content");

function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (character) => ({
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

function recentRows(recent) {
    if (recent.length === 0) {
        return `<tr><td colspan="5">Nothing triaged yet.</td></tr>`;
    }
    return recent
        .map((ticket) => {
            const category = ticket.final_category || ticket.ai_category;
            const priority = ticket.final_priority || ticket.ai_priority;
            const actor = ticket.resolved_by || "waiting";
            return `
                <tr>
                    <td class="num">#${ticket.id}</td>
                    <td>${escapeHtml(ticket.subject)}</td>
                    <td><span class="tag">${category}</span></td>
                    <td><span class="tag ${priority}">${priority}</span></td>
                    <td><span class="tag ${actor === "ai" ? "ai" : ""}">${actor}</span></td>
                </tr>`;
        })
        .join("");
}

async function load() {
    let data;
    try {
        const response = await fetch("/api/stats");
        data = await response.json();
    } catch (error) {
        content.innerHTML = `<div class="error">Could not load statistics: ${escapeHtml(error.message)}</div>`;
        return;
    }

    const summary = data.summary;
    const routing = [
        ["automatic", summary.resolved_by_ai],
        ["human", summary.resolved_by_human],
    ].filter(([, count]) => count > 0);

    content.innerHTML = `
        <div class="tiles">
            ${tile("Tickets received", summary.total)}
            ${tile("Routed automatically", summary.resolved_by_ai)}
            ${tile("Approved by a human", summary.resolved_by_human)}
            ${tile("Average confidence", summary.average_confidence.toFixed(2))}
        </div>
        <div class="split">
            <section class="card">
                <h2>Tickets per category</h2>
                ${chart(Object.entries(summary.by_category))}
            </section>
            <section class="card">
                <h2>Who decided</h2>
                ${chart(routing, (name) => (name === "human" ? "human" : ""))}
                <h2 style="margin-top:22px">Priority</h2>
                ${chart(Object.entries(summary.by_priority))}
            </section>
        </div>
        <section class="card">
            <h2>Latest tickets${summary.pending ? ` &middot; ${summary.pending} awaiting review` : ""}</h2>
            <table>
                <thead>
                    <tr><th>Id</th><th>Subject</th><th>Category</th><th>Priority</th><th>Resolved by</th></tr>
                </thead>
                <tbody>${recentRows(data.recent)}</tbody>
            </table>
        </section>`;
}

load();
setInterval(load, 5000);
