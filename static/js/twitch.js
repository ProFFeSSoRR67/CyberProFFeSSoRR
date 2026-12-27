const twitchStatus = document.getElementById("twitch-status");
let twitchReport;
let twitchChart;
let metric = "average";

function shares(counts) {
    const entries = [...counts].filter(([, n]) => n > 0);
    const total = entries.reduce((sum, [, n]) => sum + n, 0);
    return entries.map(([key, n]) => [key, Math.round(1000 * n / total) / 10]);
}

function renderTwitch() {
    if (!twitchReport) return;
    const daily = twitchReport.daily;
    const end = daily.at(-1).date;
    const start = periodStart(end, currentPeriod);
    const days = daily.filter(row => row.date >= start);
    const dateLabel = value => value.split("-").reverse().join(".");
    twitchStatus.textContent = (twitchReport.stale ? "Сохранённый отчёт · " : "") +
        (daily[0].date > start ? "Неполный период · " : "") +
        dateLabel(days[0].date) + " — " + dateLabel(end);

    const games = new Map();
    const week = new Map(["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"].map(day => [day, 0]));
    const sizes = new Map(["До 5", "5–9", "10–19", "20+"].map(key => [key, 0]));
    let samples = 0, viewers = 0, seconds = 0, peak = null, followers = null;
    const points = [];
    for (const row of days) {
        let average = null, hours = null;
        if (row.samples) {
            samples += row.samples;
            viewers += row.viewer_sum;
            peak = Math.max(peak ?? 0, row.peak);
            average = row.viewer_sum / row.samples;
            const band = average < 5 ? "До 5" : average < 10 ? "5–9" : average < 20 ? "10–19" : "20+";
            sizes.set(band, sizes.get(band) + 1);
        }
        if (row.games) {
            const weekday = [...week.keys()][(new Date(row.date).getUTCDay() + 6) % 7];
            const duration = Object.values(row.games).reduce((a, b) => a + b, 0);
            hours = duration / 3600;
            seconds += duration;
            week.set(weekday, week.get(weekday) + duration);
            for (const [game, time] of Object.entries(row.games)) {
                games.set(game, (games.get(game) || 0) + time);
            }
        }
        followers = row.followers ?? followers;
        const value = {...row, average, hours}[metric];
        if (Number.isFinite(value)) points.push([dateLabel(row.date), +value.toFixed(2)]);
    }
    const cards = {followers, peak, average: samples ? +(viewers / samples).toFixed(1) : null,
        hours: seconds ? +(seconds / 3600).toFixed(1) : null};
    for (const [id, value] of Object.entries(cards)) {
        document.getElementById("tw-" + id).textContent = formatNumber(value);
    }
    const sorted = [...games].sort((a, b) => b[1] - a[1]);
    if (sorted.length > 7) sorted.push(["Другие", sorted.splice(6).reduce((n, [, v]) => n + v, 0)]);
    renderRing(document.getElementById("tw-games"), shares(sorted));
    renderRing(document.getElementById("tw-week"), shares(week));
    renderRing(document.getElementById("tw-sizes"), shares(sizes));

    const note = document.getElementById("twitch-note");
    note.textContent = points.length ? "Только дни с замерами · Последний замер " + points.at(-1)[0]
        : "За этот период нет замеров";
    twitchChart?.destroy();
    const canvas = document.getElementById("twitch-chart");
    canvas.parentElement.hidden = !points.length;
    if (!points.length) return;
    twitchChart = new Chart(canvas, {
        type: metric === "followers" ? "line" : "bar",
        data: {labels: points.map(p => p[0]), datasets: [{
            label: document.querySelector('[data-metric="' + metric + '"]').textContent,
            data: points.map(p => p[1]), borderColor: "#c6abff", borderWidth: 2,
            backgroundColor: metric === "followers" ? "#bc93ff22" : "#bc93ff99",
            borderRadius: 5, fill: true, pointRadius: points.length > 40 ? 1 : 3
        }]},
        options: {responsive: true, maintainAspectRatio: false,
            plugins: {legend: {display: false}},
            scales: {
                x: {ticks: {color: "#ccd6ed", maxTicksLimit: 8}},
                y: {beginAtZero: metric !== "followers", ticks: {color: "#ccd6ed"},
                    grid: {color: "#ffffff14"}}
            }
        }
    });
}

for (const button of document.querySelectorAll("[data-period], [data-metric]")) {
    button.addEventListener("click", () => {
        if (button.dataset.metric) metric = button.dataset.metric;
        else currentPeriod = button.dataset.period;
        for (const sibling of button.parentElement.children) {
            sibling.classList.toggle("active", sibling === button);
            sibling.setAttribute("aria-pressed", String(sibling === button));
        }
        renderTwitch();
    });
}

async function refreshTwitch() {
    try {
        const response = await fetch("/api/twitch", {cache: "no-store"});
        if (!response.ok) throw new Error("Twitch data unavailable");
        twitchReport = await response.json();
        renderTwitch();
    } catch {
        twitchStatus.textContent = "Не удалось обновить статистику Twitch";
    }
    setTimeout(refreshTwitch, 600000);
}
refreshTwitch();
