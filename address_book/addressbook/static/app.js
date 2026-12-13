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
      const res = await fetch(form.action, { method: "POST", credentials: "same-origin",
                                             headers: { Accept: "application/json" },
                                             body: new URLSearchParams(new FormData(form)) });
      if (!res.ok) throw new Error(res.status);
      const data = await res.json();
      btn.classList.toggle("on", !!data.value);
      const bday = form.closest(".bday");
      if (bday) bday.classList.toggle("sent", !!data.value);
      if (data.written) {
        const w = form.closest(".recipient")?.querySelector("[data-field=written] button");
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

// Show or hide parts of a form depending on another field: data-show-if="name=value", data-hide-if="name=value".
(function () {
  const els = document.querySelectorAll("[data-show-if],[data-hide-if]");
  if (!els.length) return;
  function current(form, name) {
    const field = form.querySelector("[name=" + name + "]");
    if (!field) return "";
    if (field.type === "radio") {
      const on = form.querySelector("[name=" + name + "]:checked");
      return on ? on.value : "";
    }
    return field.value;
  }
  function sync() {
    els.forEach(function (el) {
      const rule = el.getAttribute("data-show-if") || el.getAttribute("data-hide-if");
      const [name, value] = rule.split("=");
      const match = current(el.closest("form") || document, name) === value;
      el.hidden = el.hasAttribute("data-show-if") ? !match : match;
      if (el.hidden) {
        el.querySelectorAll("input[type=radio]:checked").forEach(function (r) {
          if (el.tagName === "LABEL") r.checked = false;
        });
      }
    });
  }
  document.addEventListener("change", sync);
  sync();
})();

// Files are fetched from inside the add-on page and saved from memory. Opening an
// add-on URL in a new tab or a separate download often fails with "401: Unauthorized",
// because Home Assistant only lets the add-on's own panel through.
(function () {
  async function fetchBlob(url) {
    const res = await fetch(url, { credentials: "same-origin" });
    if (!res.ok) throw new Error(res.status);
    return res.blob();
  }
  function saveBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }
  document.addEventListener("click", async function (e) {
    const link = e.target.closest("a[data-download]");
    if (!link) return;
    e.preventDefault();
    try {
      saveBlob(await fetchBlob(link.href), link.getAttribute("data-download"));
    } catch (err) {
      window.location.href = link.href;
    }
  });

  // Label PDFs: preview on the page, print the preview, or save it.
  document.querySelectorAll("[data-pdf]").forEach(async function (box) {
    const frame = box.querySelector("[data-pdf-frame]");
    const status = box.querySelector("[data-pdf-status]");
    let blob = null;
    function say(text) { if (status) { status.textContent = text; status.hidden = !text; } }
    try {
      blob = await fetchBlob(box.getAttribute("data-pdf"));
      if (frame) frame.src = URL.createObjectURL(new Blob([blob], { type: "application/pdf" }));
    } catch (err) {
      say("Couldn't load the PDF here. Use the link below instead.");
    }
    const printBtn = box.querySelector("[data-pdf-print]");
    if (printBtn) printBtn.addEventListener("click", function () {
      try {
        frame.contentWindow.focus();
        frame.contentWindow.print();
      } catch (err) {
        say("Your browser wouldn't print from here. Download the PDF and print that.");
      }
    });
    const saveBtn = box.querySelector("[data-pdf-save]");
    if (saveBtn) saveBtn.addEventListener("click", async function () {
      try {
        saveBlob(blob || await fetchBlob(box.getAttribute("data-pdf")), box.getAttribute("data-filename") || "labels.pdf");
      } catch (err) {
        say("Couldn't download the PDF. Use the link below instead.");
      }
    });
  });
})();

// Search as you type on the Households list.
(function () {
  const list = document.querySelector("[data-live-list]");
  const box = document.querySelector("header .search input[name=q]");
  if (!list || !box) return;
  let timer = null, last = box.value;
  box.addEventListener("input", function () {
    clearTimeout(timer);
    timer = setTimeout(async function () {
      const q = box.value.trim();
      if (q === last) return;
      last = q;
      const url = new URL(window.location.href);
      if (q) url.searchParams.set("q", q); else url.searchParams.delete("q");
      try {
        const res = await fetch(url.toString(), { credentials: "same-origin" });
        if (!res.ok || box.value.trim() !== q) return;
        const doc = new DOMParser().parseFromString(await res.text(), "text/html");
        const fresh = doc.querySelector("[data-live-list]");
        if (fresh) {
          list.innerHTML = fresh.innerHTML;
          list.querySelectorAll('form[method="post" i]').forEach(function (form) {
            if (!form.querySelector("[name]")) {
              const field = document.createElement("input");
              field.type = "hidden"; field.name = "_"; field.value = "1";
              form.appendChild(field);
            }
          });
          history.replaceState(null, "", url.toString());
        }
      } catch (err) { /* Enter still searches the old way */ }
    }, 250);
  });
})();

// Country picker: type to filter, or tap ▾ for the whole list. Free text is still allowed.
(function () {
  function plain(s) { return s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, ""); }
  document.querySelectorAll("[data-combo]").forEach(function (box) {
    const input = box.querySelector("[data-combo-input]");
    const list = box.querySelector("[data-combo-list]");
    const toggle = box.querySelector("[data-combo-toggle]");
    const options = JSON.parse(box.querySelector("[data-combo-options]").textContent);
    let shown = [], active = -1;

    function open(all) {
      const q = plain(input.value.trim());
      if (all || !q) {
        shown = options.slice();
      } else {
        const starts = options.filter(function (o) { return plain(o).startsWith(q); });
        const within = options.filter(function (o) { return !plain(o).startsWith(q) && plain(o).includes(q); });
        shown = starts.concat(within);
      }
      list.innerHTML = "";
      shown.forEach(function (o, i) {
        const li = document.createElement("li");
        li.textContent = o;
        li.setAttribute("role", "option");
        li.id = list.id + "-" + i;
        // Keep the text box focused when an option is pressed, then choose it.
        li.addEventListener("pointerdown", function (e) { e.preventDefault(); });
        li.addEventListener("mousedown", function (e) { e.preventDefault(); });
        li.addEventListener("click", function () { choose(o); });
        list.appendChild(li);
      });
      if (!shown.length) {
        const li = document.createElement("li");
        li.className = "none";
        li.textContent = "Not in the list. That's fine, it'll be saved as typed.";
        list.appendChild(li);
      }
      active = -1;
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
      const current = shown.indexOf(input.value.trim());
      if (current >= 0) highlight(current);
    }
    function close() {
      list.hidden = true;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
    }
    function highlight(i) {
      const items = list.querySelectorAll("li[role=option]");
      items.forEach(function (li) { li.classList.remove("active"); });
      if (i < 0 || i >= items.length) { active = -1; return; }
      active = i;
      items[i].classList.add("active");
      items[i].scrollIntoView({ block: "nearest" });
      input.setAttribute("aria-activedescendant", items[i].id);
    }
    function choose(o) {
      input.value = o;
      close();
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }

    input.addEventListener("input", function () { open(false); });
    // Tapping a box that already holds a country shows the whole list, so it's easy to change.
    input.addEventListener("click", function () { if (list.hidden) open(options.indexOf(input.value.trim()) >= 0); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        if (list.hidden) open(false); else highlight(Math.min(active + 1, shown.length - 1));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        highlight(Math.max(active - 1, 0));
      } else if (e.key === "Enter" && !list.hidden && active >= 0) {
        e.preventDefault();
        choose(shown[active]);
      } else if (e.key === "Escape" || e.key === "Tab") {
        close();
      }
    });
    input.addEventListener("blur", function () { setTimeout(close, 150); });
    toggle.addEventListener("pointerdown", function (e) { e.preventDefault(); });
    toggle.addEventListener("mousedown", function (e) { e.preventDefault(); });
    toggle.addEventListener("click", function () {
      if (list.hidden) { input.focus(); open(true); } else { close(); }
    });
    document.addEventListener("click", function (e) { if (!box.contains(e.target)) close(); });
  });
})();

// Buttons that fill a text box with a suggestion: data-fill="#field" data-value="…".
document.addEventListener("click", function (e) {
  const b = e.target.closest("[data-fill]");
  if (!b) return;
  const field = document.querySelector(b.getAttribute("data-fill"));
  if (field) { field.value = b.getAttribute("data-value"); field.focus(); }
});

// Some browsers and the Home Assistant app have trouble with forms that send nothing,
// so every POST form carries at least one field.
document.querySelectorAll('form[method="post"]').forEach(function (form) {
  if (!form.querySelector("[name]")) {
    const field = document.createElement("input");
    field.type = "hidden"; field.name = "_"; field.value = "1";
    form.appendChild(field);
  }
});

// Forms with data-async run in the background and show the result in place, then reload.
document.querySelectorAll("form[data-async]").forEach(function (form) {
  form.addEventListener("submit", async function (e) {
    e.preventDefault();
    const button = form.querySelector("button");
    const status = form.querySelector("[data-async-status]");
    function say(text) { if (status) { status.textContent = text; status.hidden = false; } }
    if (button) button.disabled = true;
    say(form.getAttribute("data-async-wait") || "Working…");
    try {
      const res = await fetch(form.getAttribute("data-async"), {
        method: "POST", credentials: "same-origin", body: new URLSearchParams(new FormData(form)),
      });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      say(data.status || "Done.");
      setTimeout(function () { window.location.reload(); }, 2500);
    } catch (err) {
      say("That didn't work (" + err.message + "). Try again in a moment; if it keeps happening, the Address Book log will say why.");
    } finally {
      if (button) button.disabled = false;
    }
  });
});

// Search as you type everywhere else: matching households drop down under the header search box.
(function () {
  const form = document.querySelector("header form[data-suggest]");
  if (!form || document.querySelector("[data-live-list]")) return;  // the Households list updates itself
  const box = form.querySelector("input[name=q]");
  const list = form.querySelector(".suggest-list");
  const base = document.body.dataset.base || "";
  let timer = null, asked = "", active = -1;

  function close() { list.hidden = true; list.innerHTML = ""; active = -1; box.setAttribute("aria-expanded", "false"); }
  function items() { return Array.from(list.querySelectorAll("a")); }
  function highlight(i) {
    const all = items();
    all.forEach(function (a, n) { a.classList.toggle("on", n === i); });
    active = i;
  }
  function show(data) {
    list.innerHTML = "";
    if (!data.results.length) {
      const li = document.createElement("li");
      li.className = "none";
      li.textContent = "No households match “" + data.q + "”";
      list.appendChild(li);
    }
    data.results.forEach(function (r) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = base + "/households/" + Number(r.id);
      a.setAttribute("role", "option");
      const b = document.createElement("b");
      b.textContent = r.name;
      a.appendChild(b);
      if (r.where) {
        const small = document.createElement("small");
        small.textContent = r.where;
        a.appendChild(small);
      }
      li.appendChild(a);
      list.appendChild(li);
    });
    if (data.total > data.results.length) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = base + "/households?q=" + encodeURIComponent(data.q);
      a.className = "all";
      a.textContent = "See all " + data.total + " results";
      li.appendChild(a);
      list.appendChild(li);
    }
    list.hidden = false;
    active = -1;
    box.setAttribute("aria-expanded", "true");
  }
  box.addEventListener("input", function () {
    clearTimeout(timer);
    const q = box.value.trim();
    if (q.length < 2) { asked = ""; close(); return; }
    timer = setTimeout(async function () {
      asked = q;
      try {
        const res = await fetch(base + "/search/suggest?q=" + encodeURIComponent(q), { credentials: "same-origin" });
        if (!res.ok || box.value.trim() !== q || asked !== q) return;
        show(await res.json());
      } catch (err) { /* Enter still opens the full results */ }
    }, 200);
  });
  box.addEventListener("keydown", function (e) {
    const all = items();
    if (list.hidden || !all.length) return;
    if (e.key === "ArrowDown") { e.preventDefault(); highlight(Math.min(all.length - 1, active + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); highlight(Math.max(-1, active - 1)); }
    else if (e.key === "Enter" && active >= 0) { e.preventDefault(); window.location.href = all[active].href; }
    else if (e.key === "Escape") { close(); }
  });
  document.addEventListener("click", function (e) { if (!form.contains(e.target)) close(); });
})();

// Filter chips scroll sideways on a phone: keep the selected one in view.
document.querySelectorAll(".chips").forEach(function (row) {
  const on = row.querySelector("a.on");
  if (on && on.offsetLeft + on.offsetWidth > row.clientWidth) row.scrollLeft = on.offsetLeft - 8;
});

// "Add to this year" on the Christmas page: type to find a household instead of scrolling a long list.
// Without this script the plain drop-down list still works.
document.querySelectorAll("form[data-household-pick]").forEach(function (form) {
  const select = form.querySelector("[data-pick-select]");
  const box = form.querySelector("[data-pick-input]");
  const list = form.querySelector("[data-pick-list]");
  let options = [];
  try { options = JSON.parse(form.querySelector("[data-pick-options]").textContent); } catch (err) { return; }
  select.hidden = true;
  select.required = false;
  box.hidden = false;
  let active = -1;

  function close() { list.hidden = true; list.innerHTML = ""; active = -1; }
  function choose(o) {
    select.value = String(o.id);
    box.value = o.name + (o.where ? " · " + o.where : "");
    box.classList.add("chosen");
    close();
  }
  function show() {
    const words = box.value.toLowerCase().split(/\s+/).filter(Boolean);
    select.value = "";
    box.classList.remove("chosen");
    list.innerHTML = "";
    if (!words.length) { close(); return; }
    const found = options.filter(function (o) { return words.every(function (w) { return o.find.indexOf(w) >= 0; }); });
    found.slice(0, 8).forEach(function (o, i) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = "#";
      a.setAttribute("role", "option");
      const b = document.createElement("b");
      b.textContent = o.name;
      a.appendChild(b);
      if (o.where) { const s = document.createElement("small"); s.textContent = o.where; a.appendChild(s); }
      a.addEventListener("click", function (e) { e.preventDefault(); choose(o); });
      li.appendChild(a);
      list.appendChild(li);
    });
    if (!found.length) {
      const li = document.createElement("li");
      li.className = "none";
      li.textContent = "No household matches. Add the household first, from Households.";
      list.appendChild(li);
    } else if (found.length > 8) {
      const li = document.createElement("li");
      li.className = "none";
      li.textContent = (found.length - 8) + " more: keep typing to narrow it down";
      list.appendChild(li);
    }
    list.hidden = false;
    active = -1;
  }
  box.addEventListener("input", show);
  box.addEventListener("keydown", function (e) {
    const links = Array.from(list.querySelectorAll("a"));
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!links.length) return;
      e.preventDefault();
      active = e.key === "ArrowDown" ? Math.min(links.length - 1, active + 1) : Math.max(0, active - 1);
      links.forEach(function (a, n) { a.classList.toggle("on", n === active); });
    } else if (e.key === "Enter" && !list.hidden) {
      e.preventDefault();
      if (links[Math.max(active, 0)]) links[Math.max(active, 0)].click();
    } else if (e.key === "Escape") { close(); }
  });
  form.addEventListener("submit", function (e) {
    if (!select.value) { e.preventDefault(); box.focus(); show(); }
  });
  document.addEventListener("click", function (e) { if (!form.contains(e.target)) close(); });
});

// Find someone on the Christmas list as you type, without scrolling. The list is fetched from the add-on
// (the same page with ?find=), so it covers everyone this year whichever filter is chosen.
(function () {
  const form = document.querySelector("form[data-xmas-find]");
  if (!form || !document.querySelector("[data-xmas-results]")) return;
  const box = form.querySelector("input[name=find]");
  let timer = null, asked = null;
  async function refresh() {
    const q = box.value.trim();
    const url = new URL(form.action, window.location.href);
    url.searchParams.set("show", form.querySelector("input[name=show]").value);
    if (q) url.searchParams.set("find", q);
    asked = url.toString();
    try {
      const res = await fetch(url, { credentials: "same-origin" });
      if (!res.ok || asked !== url.toString()) return;
      const doc = new DOMParser().parseFromString(await res.text(), "text/html");
      const fresh = doc.querySelector("[data-xmas-results]");
      const current = document.querySelector("[data-xmas-results]");
      if (!fresh || !current) return;
      current.replaceWith(fresh);
      window.history.replaceState(null, "", url.pathname + url.search);
    } catch (err) { /* Enter still searches */ }
  }
  box.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(refresh, 250); });
  // On a phone the keyboard takes half the screen: bring the box to the top so the matches show under it.
  box.addEventListener("focus", function () {
    setTimeout(function () { form.scrollIntoView({ block: "start", behavior: "smooth" }); }, 250);
  });
  form.addEventListener("submit", function (e) { e.preventDefault(); clearTimeout(timer); refresh(); box.blur(); });
})();

// Type-ahead pickers that fill a hidden id, such as "Whose?" for godchildren and godparents:
// <div data-picker> with a JSON list [data-pick-options], a text box [data-pick-input],
// a hidden [data-pick-value] and a list [data-pick-list].
document.querySelectorAll("[data-picker]").forEach(function (wrap) {
  const box = wrap.querySelector("[data-pick-input]");
  const value = wrap.querySelector("[data-pick-value]");
  const list = wrap.querySelector("[data-pick-list]");
  let options = [];
  try { options = JSON.parse(wrap.querySelector("[data-pick-options]").textContent); } catch (err) { return; }
  let active = -1;
  function close() { list.hidden = true; list.innerHTML = ""; active = -1; }
  function choose(o) {
    value.value = String(o.id);
    box.value = o.name;
    box.classList.add("chosen");
    close();
  }
  function show() {
    const words = box.value.toLowerCase().split(/\s+/).filter(Boolean);
    value.value = "";
    box.classList.remove("chosen");
    list.innerHTML = "";
    if (!words.length) { close(); return; }
    const found = options.filter(function (o) { return words.every(function (w) { return o.find.indexOf(w) >= 0; }); });
    found.slice(0, 8).forEach(function (o) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = "#";
      a.setAttribute("role", "option");
      const b = document.createElement("b");
      b.textContent = o.name;
      a.appendChild(b);
      if (o.where) { const s = document.createElement("small"); s.textContent = o.where; a.appendChild(s); }
      a.addEventListener("click", function (e) { e.preventDefault(); choose(o); });
      li.appendChild(a);
      list.appendChild(li);
    });
    if (!found.length) {
      const li = document.createElement("li");
      li.className = "none";
      li.textContent = "Nobody in the address book matches";
      list.appendChild(li);
    }
    list.hidden = false;
  }
  box.addEventListener("input", show);
  box.addEventListener("keydown", function (e) {
    const links = Array.from(list.querySelectorAll("a"));
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!links.length) return;
      e.preventDefault();
      active = e.key === "ArrowDown" ? Math.min(links.length - 1, active + 1) : Math.max(0, active - 1);
      links.forEach(function (a, n) { a.classList.toggle("on", n === active); });
    } else if (e.key === "Enter" && !list.hidden) {
      e.preventDefault();
      if (links[Math.max(active, 0)]) links[Math.max(active, 0)].click();
    } else if (e.key === "Escape") { close(); }
  });
  document.addEventListener("click", function (e) { if (!wrap.contains(e.target)) close(); });
});

// A clear (×) button inside every search box, shown whenever there's text in it, not only while it has focus.
// Clearing fires an "input" event, so live lists, filters and pickers update as if the text was deleted.
document.querySelectorAll('input[type="search"]').forEach(function (box) {
  const wrap = document.createElement("span");
  wrap.className = "search-wrap";
  box.parentNode.insertBefore(wrap, box);
  wrap.appendChild(box);
  const clear = document.createElement("button");
  clear.type = "button";
  clear.className = "search-clear";
  clear.setAttribute("aria-label", "Clear");
  clear.textContent = "×";
  wrap.appendChild(clear);
  function update() { wrap.classList.toggle("has-text", box.value !== ""); }
  box.addEventListener("input", update);
  clear.addEventListener("click", function () {
    box.value = "";
    update();
    box.dispatchEvent(new Event("input", { bubbles: true }));
    box.focus();
  });
  update();
});
