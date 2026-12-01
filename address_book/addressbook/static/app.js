// Small progressive enhancements; every action also works as a plain form.
(function () {
  // Tick-off buttons on the Christmas page update in place.
  document.addEventListener("submit", async function (e) {
    const form = e.target;
    if (!form.matches("form[data-toggle]")) return;
    e.preventDefault();
    const btn = form.querySelector("button");
    btn.disabled = true;
    try {
      const res = await fetch(form.action, { method: "POST", headers: { Accept: "application/json" } });
      if (!res.ok) throw new Error(res.status);
      const data = await res.json();
      btn.classList.toggle("on", !!data.value);
      if (data.written) {
        const w = form.closest(".recipient").querySelector("[data-field=written] button");
        if (w) w.classList.add("on");
      }
    } catch (err) {
      form.submit();
    } finally {
      btn.disabled = false;
    }
  });

  // Confirm dangerous actions.
  document.addEventListener("submit", function (e) {
    const msg = e.target.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) e.preventDefault();
  });

  // "Select all" checkboxes.
  document.querySelectorAll("[data-select-all]").forEach(function (box) {
    box.addEventListener("change", function () {
      document.querySelectorAll(box.getAttribute("data-select-all")).forEach(function (c) {
        c.checked = box.checked;
      });
    });
  });

  // Person/pet switch on the member form.
  const kind = document.querySelectorAll("input[name=kind]");
  function syncKind() {
    const pet = document.querySelector("input[name=kind]:checked")?.value === "pet";
    document.querySelectorAll("[data-person]").forEach((el) => (el.hidden = pet));
    document.querySelectorAll("[data-pet]").forEach((el) => (el.hidden = !pet));
  }
  kind.forEach((k) => k.addEventListener("change", syncKind));
  if (kind.length) syncKind();

  // Birthday import: show household picker when "new person" is chosen.
  document.querySelectorAll("select[data-newhh]").forEach(function (sel) {
    const target = document.getElementById(sel.getAttribute("data-newhh"));
    function sync() { if (target) target.hidden = sel.value !== "new"; }
    sel.addEventListener("change", sync);
    sync();
  });
})();

// "Paste a whole address": split it into the fields below.
(function () {
  const base = document.body.getAttribute("data-base") || "";
  async function split(box) {
    const text = box.value.trim();
    if (!text) return;
    const fs = box.closest("[data-address]");
    try {
      const body = new URLSearchParams({ text: text });
      const res = await fetch(base + "/address/split", { method: "POST", body: body });
      if (!res.ok) throw new Error(res.status);
      const data = await res.json();
      Object.keys(data).forEach(function (k) {
        const input = fs.querySelector("[name=" + k + "]");
        if (input) input.value = data[k];
      });
      const note = fs.querySelector("[data-paste-status]");
      if (note) note.hidden = false;
    } catch (err) {
      /* leave the fields for typing by hand */
    }
  }
  document.querySelectorAll("[data-paste-address]").forEach(function (box) {
    box.addEventListener("paste", function () { setTimeout(function () { split(box); }, 0); });
    box.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); split(box); }
    });
  });
  document.querySelectorAll("[data-split-address]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      split(btn.closest("[data-address]").querySelector("[data-paste-address]"));
    });
  });
})();
