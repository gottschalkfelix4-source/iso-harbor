/* ISO Harbor – small progressive enhancements, no framework. */
(function () {
  "use strict";

  const $ = (selector, scope = document) => scope.querySelector(selector);
  const $$ = (selector, scope = document) => Array.from(scope.querySelectorAll(selector));

  const toastEl = $("#toast");
  let toastTimer = null;
  function toast(message, type) {
    if (!toastEl) return;
    toastEl.textContent = message;
    toastEl.className = "toast show" + (type ? " " + type : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastEl.className = "toast";
    }, 4200);
  }

  /* ---------- theme ---------- */
  const root = document.documentElement;
  const themeButton = $(".theme-toggle");
  if (themeButton) {
    themeButton.addEventListener("click", () => {
      const current = root.dataset.theme || "dark";
      const next = current === "dark" ? "light" : "dark";
      root.dataset.theme = next;
      try {
        localStorage.setItem("isoharbor-theme", next);
      } catch (e) {}
    });
  }

  /* ---------- catalog search & filters ---------- */
  const searchInput = $("#system-search");
  const cards = $$("#system-grid .system-card");
  const filterChips = $$("[data-filter]");
  const emptyState = $("#empty-state");
  const searchCount = $("#search-count");
  let activeFilter = "all";

  function applyCatalogFilter() {
    if (!cards.length) return;
    const query = (searchInput?.value || "").trim().toLowerCase();
    let visible = 0;
    cards.forEach((card) => {
      const matchesQuery = !query || (card.dataset.search || "").includes(query);
      const matchesCategory =
        activeFilter === "all" || card.dataset.category === activeFilter;
      const show = matchesQuery && matchesCategory;
      card.hidden = !show;
      if (show) visible += 1;
    });
    if (emptyState) emptyState.hidden = visible !== 0;
    if (searchCount) searchCount.textContent = String(visible);
  }

  searchInput?.addEventListener("input", applyCatalogFilter);
  filterChips.forEach((chip) => {
    chip.addEventListener("click", () => {
      activeFilter = chip.dataset.filter || "all";
      filterChips.forEach((other) => other.classList.toggle("active", other === chip));
      applyCatalogFilter();
    });
  });

  /* ---------- table search ---------- */
  const downloadSearch = $("#download-search");
  if (downloadSearch) {
    const rows = $$("#download-table tbody tr");
    const count = $("#download-count");
    const empty = $("#download-empty");
    downloadSearch.addEventListener("input", () => {
      const query = downloadSearch.value.trim().toLowerCase();
      let visible = 0;
      rows.forEach((row) => {
        const show = !query || (row.dataset.search || "").includes(query);
        row.hidden = !show;
        if (show) visible += 1;
      });
      if (count) count.textContent = String(visible);
      if (empty) empty.hidden = visible !== 0;
    });
  }

  /* ---------- clipboard ---------- */
  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (e) {
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      return ok;
    }
  }

  $$("[data-copy]").forEach((button) => {
    button.addEventListener("click", async () => {
      const ok = await copyText(button.dataset.copy || "");
      toast(ok ? "Prüfsumme kopiert." : "Kopieren nicht möglich.", ok ? "success" : "error");
    });
  });

  /* ---------- API helpers ---------- */
  async function api(url, options = {}) {
    const response = await fetch(url, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    let data = null;
    try {
      data = await response.json();
    } catch (e) {}
    if (!response.ok) {
      if (response.status === 401) {
        window.location.href = "/admin/login?next=" + encodeURIComponent(window.location.pathname);
        throw new Error("Anmeldung erforderlich.");
      }
      throw new Error((data && data.detail) || "Die Aktion ist fehlgeschlagen.");
    }
    return data;
  }

  function busy(button, text) {
    if (!button) return;
    button.dataset.original = button.innerHTML;
    button.disabled = true;
    button.textContent = text || "Bitte warten…";
  }

  function unbusy(button) {
    if (!button) return;
    if (button.dataset.original) button.innerHTML = button.dataset.original;
    button.disabled = false;
  }

  /* ---------- follow toggle ---------- */
  $$("[data-follow-toggle]").forEach((button) => {
    button.addEventListener("click", async () => {
      const systemId = button.dataset.followToggle;
      const disable = button.dataset.followMode === "off";
      busy(button, disable ? "Deaktiviere…" : "Aktiviere…");
      try {
        await api("/api/admin/systems/" + encodeURIComponent(systemId), {
          method: "PATCH",
          body: JSON.stringify(
            disable ? { auto_download: false } : { followed: true, auto_download: true }
          ),
        });
        toast(
          disable
            ? "Auto-Mirror deaktiviert. Vorhandene Dateien bleiben erhalten."
            : "Auto-Mirror aktiviert. Synchronisierung läuft.",
          "success"
        );
        setTimeout(() => window.location.reload(), 1000);
      } catch (error) {
        unbusy(button);
        toast(error.message, "error");
      }
    });
  });

  /* ---------- sync system ---------- */
  $$("[data-sync-system]").forEach((button) => {
    button.addEventListener("click", async () => {
      const systemId = button.dataset.syncSystem;
      busy(button, "Prüfe Quellen…");
      try {
        await api("/api/admin/systems/" + encodeURIComponent(systemId) + "/sync", {
          method: "POST",
        });
        toast("Synchronisierung gestartet.", "success");
        setTimeout(() => window.location.reload(), 1400);
      } catch (error) {
        unbusy(button);
        toast(error.message, "error");
      }
    });
  });

  /* ---------- queue download ---------- */
  $$("[data-queue]").forEach((button) => {
    button.addEventListener("click", async () => {
      const releaseId = button.dataset.queue;
      let force = button.dataset.force === "1";
      busy(button, "Reihe ein…");
      try {
        try {
          await api("/api/admin/releases/" + encodeURIComponent(releaseId) + "/download", {
            method: "POST",
            body: JSON.stringify({ force }),
          });
        } catch (error) {
          if (!force && /Prüfsumme/i.test(error.message)) {
            const confirmed = window.confirm(
              "Für diese Datei gibt es keine veröffentlichte Prüfsumme. " +
                "Der Download kann nicht verifiziert werden. Trotzdem spiegeln?"
            );
            if (!confirmed) {
              unbusy(button);
              return;
            }
            force = true;
            await api("/api/admin/releases/" + encodeURIComponent(releaseId) + "/download", {
              method: "POST",
              body: JSON.stringify({ force: true }),
            });
          } else {
            throw error;
          }
        }
        toast("Download eingereiht.", "success");
        setTimeout(() => window.location.reload(), 1400);
      } catch (error) {
        unbusy(button);
        toast(error.message, "error");
      }
    });
  });

  /* ---------- remove local file ---------- */
  $$("[data-remove]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (!window.confirm("Lokale Kopie wirklich entfernen? Der Eintrag bleibt im Katalog.")) return;
      busy(button, "Entferne…");
      try {
        await api("/api/admin/releases/" + encodeURIComponent(button.dataset.remove) + "/file", {
          method: "DELETE",
        });
        toast("Lokale Kopie entfernt.", "success");
        setTimeout(() => window.location.reload(), 900);
      } catch (error) {
        unbusy(button);
        toast(error.message, "error");
      }
    });
  });

  /* ---------- live activity ---------- */
  const activitySection = $("[data-activity-endpoint]");
  if (activitySection) {
    const endpoint = activitySection.dataset.activityEndpoint;
    const container = $("#active-downloads");
    const count = $("#active-count");
    const statusLabels = {
      queued: "Wartet",
      downloading: "Lädt",
      verifying: "Prüft",
      ready: "Bereit",
      error: "Fehler",
      remote: "Upstream",
    };
    const statusClasses = {
      queued: "queued",
      downloading: "active",
      verifying: "active",
      ready: "ready",
      error: "error",
      remote: "muted",
    };

    function escapeHtml(value) {
      return String(value ?? "").replace(/[&<>"']/g, (character) => {
        return {
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        }[character];
      });
    }

    function formatBytes(value) {
      const number = Number(value || 0);
      if (!number) return "–";
      const units = ["B", "KB", "MB", "GB", "TB"];
      let size = number;
      let index = 0;
      while (size >= 1024 && index < units.length - 1) {
        size /= 1024;
        index += 1;
      }
      return (index === 0 ? Math.round(size) : size.toFixed(1)) + " " + units[index];
    }

    function renderActive(rows) {
      if (!container) return;
      if (!rows.length) {
        container.classList.add("is-empty");
        container.innerHTML =
          '<div class="empty-inline"><span>Keine Downloads aktiv.</span></div>';
        if (count) count.textContent = "0";
        return;
      }
      container.classList.remove("is-empty");
      container.innerHTML = rows
        .map((row) => {
          const percent = row.size ? Math.min(100, (Number(row.bytes_done || 0) / Number(row.size)) * 100) : 0;
          const label = statusLabels[row.status] || row.status;
          const cls = statusClasses[row.status] || "muted";
          const error = row.error
            ? '<span>·</span><span class="text-error">' + escapeHtml(row.error.slice(0, 80)) + "</span>"
            : "";
          return (
            '<div class="download-item">' +
            '<div class="download-item-head">' +
            '<a href="/os/' + encodeURIComponent(row.system_id) + '">' + escapeHtml(row.system_name || row.system_id) + "</a>" +
            '<span class="status-chip ' + cls + '"><span class="status-dot"></span>' + escapeHtml(label) + "</span>" +
            "</div>" +
            '<div class="mono filename-cell">' + escapeHtml(row.filename) + "</div>" +
            '<div class="progress"><span style="width:' + percent.toFixed(1) + '%"></span></div>' +
            '<div class="release-facts"><span>' + formatBytes(row.bytes_done) + " / " +
            (row.size ? formatBytes(row.size) : "?") + "</span><span>·</span><span>" +
            percent.toFixed(0) + "%</span>" + error + "</div>" +
            "</div>"
          );
        })
        .join("");
      if (count) count.textContent = String(rows.length);
    }

    let pollTimer = null;
    async function pollActivity() {
      if (document.hidden) return;
      try {
        const response = await fetch(endpoint, { credentials: "same-origin" });
        if (!response.ok) return;
        const data = await response.json();
        renderActive(data.active || []);
      } catch (e) {}
    }

    pollActivity();
    pollTimer = setInterval(pollActivity, 4000);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) pollActivity();
    });
    window.addEventListener("beforeunload", () => clearInterval(pollTimer));
  }
})();
