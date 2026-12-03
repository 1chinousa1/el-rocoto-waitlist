// Host-stand dashboard. Vanilla JS, no build step.
// Built for a tablet on flaky Wi-Fi: every request has a timeout, failures keep the
// last good list on screen with a banner, and buttons lock while a request is in flight.
"use strict";

(() => {
  const LOCATIONS = { cerritos: "Cerritos", gardena: "Gardena" };
  const STORAGE_KEY = "elrocoto.host.location";
  // Last good lists, kept on the tablet so staff can still see (and phone) guests if
  // the internet or the server goes down, even after a reload or restart.
  const SNAPSHOT_KEY = "elrocoto.host.snapshot";
  const SNAPSHOT_MAX_AGE_MS = 12 * 60 * 60 * 1000; // older than a shift: discard
  const REQUEST_TIMEOUT_MS = 8000;
  const REFRESH_MS = (Number(document.body.dataset.refreshSeconds) || 10) * 1000;
  const TICK_MS = 15000; // re-draw waited minutes between refreshes

  const $ = (id) => document.getElementById(id);
  const els = {
    queue: $("queue"),
    empty: $("empty"),
    rowTpl: $("row-tpl"),
    sync: $("sync"),
    banner: $("offline-banner"),
    bannerText: $("offline-text"),
    listLoc: $("list-loc"),
    addLoc: $("add-loc"),
    form: $("add-form"),
    name: $("f-name"),
    phone: $("f-phone"),
    party: $("f-party"),
    wait: $("f-wait"),
    formError: $("form-error"),
    addBtn: $("add-btn"),
    dialog: $("confirm-dialog"),
    confirmBody: $("confirm-body"),
    confirmTitle: $("confirm-title"),
    toast: $("toast"),
    resList: $("res-list"),
    resEmpty: $("res-empty"),
    resRowTpl: $("res-row-tpl"),
    resLoc: $("res-loc"),
    resAddLoc: $("res-add-loc"),
    resForm: $("res-form"),
    rName: $("r-name"),
    rPhone: $("r-phone"),
    rParty: $("r-party"),
    rDate: $("r-date"),
    rTime: $("r-time"),
    resFormError: $("res-form-error"),
    resButtons: [$("res-add-text"), $("res-add-only")],
    waitlistView: $("waitlist-view"),
    reservationsView: $("reservations-view"),
  };

  const VIEWS = ["waitlist", "reservations"];

  const state = {
    location: pickInitialLocation(),
    view: VIEWS.includes(new URL(location.href).searchParams.get("view"))
      ? new URL(location.href).searchParams.get("view") : "waitlist",
    entries: [], // all waiting entries, both locations
    reservations: [], // today's confirmed reservations, both locations
    fetchedAt: 0, // Date.now() of the last good refresh
    busy: new Set(), // "waitlist:12" / "reservations:3" keys with a request in flight
    refreshing: false,
    refreshTimer: null,
  };

  // --- HTTP ----------------------------------------------------------------

  class HttpError extends Error {
    constructor(status, body) {
      super(`HTTP ${status}`);
      this.status = status;
      this.body = body;
    }
  }
  class NetworkError extends Error {
    constructor(timedOut) {
      super(timedOut ? "timeout" : "network");
      this.timedOut = timedOut;
    }
  }

  async function api(method, url, body) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), REQUEST_TIMEOUT_MS);
    let resp;
    try {
      resp = await fetch(url, {
        method,
        headers: body ? { "Content-Type": "application/json" } : {},
        body: body ? JSON.stringify(body) : undefined,
        signal: ctrl.signal,
        cache: "no-store",
      });
    } catch (err) {
      throw new NetworkError(err.name === "AbortError");
    } finally {
      clearTimeout(timer);
    }
    if (resp.status === 401) {
      // Signed out (PIN changed or 30 days passed): back to the PIN page, then here.
      const here = location.pathname + location.search;
      await forgetSaved();
      location.href = `/host/login?next=${encodeURIComponent(here)}`;
      throw new HttpError(401, null);
    }
    const data = await resp.json().catch(() => null);
    if (!resp.ok) throw new HttpError(resp.status, data);
    return data;
  }

  // --- location ------------------------------------------------------------

  function pickInitialLocation() {
    // The URL wins: offline, the cached page may have been saved for the other location.
    const fromUrl = new URL(location.href).searchParams.get("location");
    if (fromUrl in LOCATIONS) return fromUrl;
    const fromServer = document.body.dataset.initialLocation;
    if (fromServer in LOCATIONS) return fromServer;
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved in LOCATIONS) return saved;
    } catch (_) { /* private mode */ }
    return "cerritos";
  }

  function setLocation(loc) {
    state.location = loc;
    try { localStorage.setItem(STORAGE_KEY, loc); } catch (_) { /* ignore */ }
    const url = new URL(location.href);
    url.searchParams.set("location", loc);
    history.replaceState(null, "", url);
    document.querySelectorAll(".loc-btn").forEach((b) => {
      b.setAttribute("aria-selected", String(b.dataset.location === loc));
    });
    els.listLoc.textContent = `· ${LOCATIONS[loc]}`;
    els.addLoc.textContent = `· ${LOCATIONS[loc]}`;
    els.resLoc.textContent = `· ${LOCATIONS[loc]}`;
    els.resAddLoc.textContent = `· ${LOCATIONS[loc]}`;
    render();
  }

  function setView(view) {
    state.view = view;
    const url = new URL(location.href);
    if (view === "waitlist") url.searchParams.delete("view");
    else url.searchParams.set("view", view);
    history.replaceState(null, "", url);
    document.querySelectorAll(".view-btn").forEach((b) => {
      b.setAttribute("aria-selected", String(b.dataset.view === view));
    });
    els.waitlistView.hidden = view !== "waitlist";
    els.reservationsView.hidden = view !== "reservations";
    render();
  }

  // --- offline snapshot ------------------------------------------------------

  function saveSnapshot() {
    if (!state.fetchedAt) return;
    try {
      localStorage.setItem(SNAPSHOT_KEY, JSON.stringify({
        savedAt: state.fetchedAt, entries: state.entries, reservations: state.reservations,
      }));
    } catch (_) { /* storage full or private mode: the live list still works */ }
  }

  function loadSnapshot() {
    try {
      const snap = JSON.parse(localStorage.getItem(SNAPSHOT_KEY) || "null");
      if (!snap || !(Date.now() - snap.savedAt < SNAPSHOT_MAX_AGE_MS)) {
        localStorage.removeItem(SNAPSHOT_KEY); // don't keep old phone numbers around
        return;
      }
      state.entries = snap.entries || [];
      state.reservations = snap.reservations || [];
      // minutes_waited was true at savedAt; waitedNow() adds the time since.
      state.fetchedAt = snap.savedAt;
    } catch (_) { /* unreadable: start empty */ }
  }

  // Signed out or locked: no guest names or phone numbers stay on the tablet, and the
  // cached copy of /host goes too, so it can't be opened offline without the PIN.
  async function forgetSaved() {
    state.fetchedAt = 0; // stops saveSnapshot() from writing it back
    try { localStorage.removeItem(SNAPSHOT_KEY); } catch (_) { /* ignore */ }
    try {
      const keys = await caches.keys();
      await Promise.all(keys.map((k) => caches.delete(k)));
    } catch (_) { /* no Cache API on plain http */ }
  }

  // --- refresh loop ----------------------------------------------------------

  async function refresh() {
    if (state.refreshing) return;
    state.refreshing = true;
    clearTimeout(state.refreshTimer);
    try {
      [state.entries, state.reservations] = await Promise.all([
        api("GET", "/api/waitlist"),
        api("GET", "/api/reservations"),
      ]);
      state.fetchedAt = Date.now();
      saveSnapshot();
      setOnline(true);
      render();
    } catch (err) {
      setOnline(false);
    } finally {
      state.refreshing = false;
      state.refreshTimer = setTimeout(refresh, REFRESH_MS);
    }
  }

  function lastUpdateTime() {
    return new Date(state.fetchedAt).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }

  function setOnline(ok) {
    els.banner.hidden = ok;
    // Offline: Seat/No-show can't reach the server, so the rows become a call list.
    document.body.classList.toggle("offline", !ok);
    els.bannerText.textContent = state.fetchedAt
      ? `No connection. This is the list as of ${lastUpdateTime()}. Tap a phone number to ` +
        "call a guest. Seat and No-show come back when the connection does."
      : "No connection, and this tablet has no saved list yet. Retrying automatically.";
    updateSyncLabel(ok);
    // Clear a stale "couldn't reach the server" note once we're back.
    if (ok && els.formError.dataset.kind === "network") showFormError("");
  }

  function updateSyncLabel(ok = els.banner.hidden) {
    if (!state.fetchedAt) {
      els.sync.textContent = ok ? "Loading…" : "Not connected";
      els.sync.classList.toggle("stale", !ok);
      return;
    }
    const time = new Date(state.fetchedAt).toLocaleTimeString([], {
      hour: "numeric", minute: "2-digit", second: "2-digit",
    });
    els.sync.textContent = ok ? `Updated ${time}` : `Offline · last update ${time}`;
    els.sync.classList.toggle("stale", !ok);
  }

  // --- rendering -------------------------------------------------------------

  function waitedNow(entry) {
    // Server sends minutes waited at fetch time; add local elapsed time so the
    // numbers keep moving even while offline.
    const extra = state.fetchedAt ? Math.floor((Date.now() - state.fetchedAt) / 60000) : 0;
    return entry.minutes_waited + extra;
  }

  function formatPhone(e164) {
    const m = /^\+1(\d{3})(\d{3})(\d{4})$/.exec(e164);
    return m ? `(${m[1]}) ${m[2]}-${m[3]}` : e164;
  }

  function fillPhone(link, e164) {
    link.textContent = formatPhone(e164);
    link.href = `tel:${e164}`;
  }

  const LATE_GRACE_MIN = 15; // reservations turn red this long after their time

  function minutesUntil(iso) {
    return Math.round((Date.parse(iso) - Date.now()) / 60000);
  }

  function itemsFor(view) {
    const list = view === "waitlist" ? state.entries : state.reservations;
    return list.filter((e) => e.location === state.location);
  }

  function render() {
    // Location badges count the current view; view badges count the current location.
    const list = state.view === "waitlist" ? state.entries : state.reservations;
    for (const loc of Object.keys(LOCATIONS)) {
      const badge = document.querySelector(`[data-count-for="${loc}"]`);
      if (badge) badge.textContent = String(list.filter((e) => e.location === loc).length);
    }
    for (const view of VIEWS) {
      const badge = document.querySelector(`[data-view-count="${view}"]`);
      if (badge) badge.textContent = String(itemsFor(view).length);
    }
    renderWaitlist();
    renderReservations();
  }

  // Only rebuild a list when what's on screen would change. Rebuilding on every
  // refresh swaps the buttons out from under a finger mid-tap and the tap is lost.
  const signatures = { waitlist: "", reservations: "" };
  function changed(view, signature) {
    if (signatures[view] === signature) return false;
    signatures[view] = signature;
    return true;
  }

  function renderWaitlist() {
    const rows = itemsFor("waitlist");
    els.empty.hidden = rows.length > 0 || !state.fetchedAt;
    const sig = JSON.stringify([state.location, rows.map((e) => [e.id, e.name, e.party_size,
      e.phone, e.quoted_wait_minutes, waitedNow(e), state.busy.has(`waitlist:${e.id}`)])]);
    if (!changed("waitlist", sig)) return;

    const frag = document.createDocumentFragment();
    for (const entry of rows) {
      const li = els.rowTpl.content.firstElementChild.cloneNode(true);
      const waited = waitedNow(entry);
      li.dataset.id = entry.id;
      li.querySelector(".name").textContent = entry.name;
      li.querySelector(".party").textContent = `Party of ${entry.party_size}`;
      fillPhone(li.querySelector(".phone"), entry.phone);
      li.querySelector(".waited").textContent = `${waited} min`;
      li.querySelector(".quoted").textContent = `quoted ${entry.quoted_wait_minutes}`;
      li.classList.toggle("over", waited > entry.quoted_wait_minutes);
      li.classList.toggle("busy", state.busy.has(`waitlist:${entry.id}`));
      frag.appendChild(li);
    }
    els.queue.replaceChildren(frag);
  }

  function renderReservations() {
    const rows = itemsFor("reservations");
    els.resEmpty.hidden = rows.length > 0 || !state.fetchedAt;
    const sig = JSON.stringify([state.location, rows.map((r) => [r.id, r.name, r.party_size,
      r.phone, r.local_time, minutesUntil(r.reserved_for), state.busy.has(`reservations:${r.id}`)])]);
    if (!changed("reservations", sig)) return;

    const frag = document.createDocumentFragment();
    for (const r of rows) {
      const li = els.resRowTpl.content.firstElementChild.cloneNode(true);
      const until = minutesUntil(r.reserved_for);
      li.dataset.id = r.id;
      li.querySelector(".name").textContent = r.name;
      li.querySelector(".party").textContent = `Party of ${r.party_size}`;
      fillPhone(li.querySelector(".phone"), r.phone);
      li.querySelector(".res-time").textContent = r.local_time;
      li.querySelector(".res-late").textContent =
        until > 0 ? `in ${until} min` : until === 0 ? "now" : `${-until} min late`;
      li.classList.toggle("over", -until >= LATE_GRACE_MIN);
      li.classList.toggle("busy", state.busy.has(`reservations:${r.id}`));
      frag.appendChild(li);
    }
    els.resList.replaceChildren(frag);
  }

  // --- toasts ----------------------------------------------------------------

  let toastTimer;
  function toast(msg, isError = false) {
    els.toast.textContent = msg;
    els.toast.classList.toggle("error", isError);
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { els.toast.hidden = true; }, isError ? 6000 : 3500);
  }

  // --- add form --------------------------------------------------------------

  function selectWaitChip() {
    const v = els.wait.value;
    document.querySelectorAll(".chip").forEach((c) => {
      c.setAttribute("aria-pressed", String(c.dataset.wait === v));
    });
  }

  function clampParty(n) {
    return Math.min(30, Math.max(1, Number.isFinite(n) ? n : 1));
  }

  function showFormError(msg, field, kind = "") {
    els.formError.textContent = msg;
    els.formError.hidden = !msg;
    els.formError.dataset.kind = msg ? kind : "";
    [els.name, els.phone, els.party, els.wait].forEach((f) => f.removeAttribute("aria-invalid"));
    if (field) {
      field.setAttribute("aria-invalid", "true");
      field.focus();
    }
  }

  // Name, phone and party size: the same checks for walk-ins and reservations.
  function validateGuest(nameEl, phoneEl, partyEl) {
    if (!nameEl.value.trim()) return ["Enter the guest's name.", nameEl];
    const digits = phoneEl.value.replace(/\D/g, "");
    const intl = phoneEl.value.trim().startsWith("+");
    const okUs = digits.length === 10 || (digits.length === 11 && digits.startsWith("1"));
    if (!(okUs || (intl && digits.length >= 8 && digits.length <= 15))) {
      return ["Enter a 10-digit mobile number.", phoneEl];
    }
    const party = Number(partyEl.value);
    if (!Number.isInteger(party) || party < 1 || party > 30) {
      return ["Party size must be 1–30.", partyEl];
    }
    return null;
  }

  function validateLocally() {
    const guestProblem = validateGuest(els.name, els.phone, els.party);
    if (guestProblem) return guestProblem;
    const wait = Number(els.wait.value);
    if (!Number.isInteger(wait) || wait < 0 || wait > 240) {
      return ["Wait must be 0–240 minutes.", els.wait];
    }
    return null;
  }

  const FIELD_BY_NAME = () => ({
    name: els.name, phone: els.phone, party_size: els.party, quoted_wait_minutes: els.wait,
  });

  async function onSubmit(ev) {
    ev.preventDefault();
    if (els.addBtn.disabled) return; // in flight: no duplicate adds on double-tap
    const problem = validateLocally();
    if (problem) return showFormError(...problem);
    showFormError("");

    const payload = {
      location: state.location,
      name: els.name.value.trim(),
      phone: els.phone.value.trim(),
      party_size: Number(els.party.value),
      quoted_wait_minutes: Number(els.wait.value),
    };
    els.addBtn.disabled = true;
    els.addBtn.textContent = "Adding…";
    try {
      const entry = await api("POST", "/api/waitlist", payload);
      toast(`Added ${entry.name} · text sent`);
      els.name.value = "";
      els.phone.value = "";
      els.party.value = "2";
      els.name.focus();
      state.entries = [...state.entries, entry];
      saveSnapshot();
      render();
      refresh();
    } catch (err) {
      if (err instanceof HttpError && err.status === 422) {
        const first = err.body?.detail?.[0];
        const field = first ? FIELD_BY_NAME()[first.loc?.[first.loc.length - 1]] : null;
        showFormError(first?.msg?.replace(/^Value error, /, "") || "Please check the form.", field);
      } else if (err instanceof NetworkError && err.timedOut) {
        // The add may have reached the server. Refresh before anyone retries.
        showFormError("No reply from the server. Check the list before trying again.");
        refresh();
      } else if (err instanceof NetworkError) {
        showFormError("Couldn't reach the server. Check the Wi-Fi and try again.", null, "network");
      } else {
        showFormError("Something went wrong. Please try again.");
      }
    } finally {
      els.addBtn.disabled = false;
      els.addBtn.textContent = "Add to waitlist";
    }
  }

  // --- add reservation (staff) -------------------------------------------------

  function todayLocal() {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  }

  function showResFormError(msg, field) {
    els.resFormError.textContent = msg;
    els.resFormError.hidden = !msg;
    [els.rName, els.rPhone, els.rParty, els.rDate, els.rTime]
      .forEach((f) => f.removeAttribute("aria-invalid"));
    if (field) {
      field.setAttribute("aria-invalid", "true");
      field.focus();
    }
  }

  function setResBusy(busy) {
    els.resButtons.forEach((b) => { b.disabled = busy; });
  }

  // Two submit buttons: "Add & text guest" and "Add, no text" (data-send-text).
  async function onResSubmit(ev) {
    ev.preventDefault();
    if (els.resButtons[0].disabled) return; // in flight: no duplicates on double-tap
    const sendText = (ev.submitter || els.resButtons[0]).dataset.sendText === "true";
    const problem = validateGuest(els.rName, els.rPhone, els.rParty)
      || (!els.rDate.value && ["Pick the date.", els.rDate])
      || (!els.rTime.value && ["Pick the time.", els.rTime]);
    if (problem) return showResFormError(...problem);
    showResFormError("");

    const payload = {
      location: state.location,
      name: els.rName.value.trim(),
      phone: els.rPhone.value.trim(),
      party_size: Number(els.rParty.value),
      date: els.rDate.value,
      time: els.rTime.value,
      send_text: sendText,
    };
    setResBusy(true);
    try {
      const r = await api("POST", "/api/reservations/staff", payload);
      toast(`Added ${r.name} · ${r.local_date} at ${r.local_time}${sendText ? " · text sent" : ""}`);
      els.rName.value = "";
      els.rPhone.value = "";
      els.rParty.value = "2";
      els.rTime.value = "";
      els.rName.focus();
      refresh(); // shows it in the list if it's for today
    } catch (err) {
      if (err instanceof HttpError && err.status === 422) {
        const detail = err.body?.detail;
        if (typeof detail === "string") {
          showResFormError(detail, els.rTime); // booking rule, e.g. time has passed
        } else {
          const first = detail?.[0];
          const byName = {
            name: els.rName, phone: els.rPhone, party_size: els.rParty,
            date: els.rDate, time: els.rTime,
          };
          showResFormError(first?.msg?.replace(/^Value error, /, "") || "Please check the form.",
            first ? byName[first.loc?.[first.loc.length - 1]] : null);
        }
      } else if (err instanceof NetworkError && err.timedOut) {
        showResFormError("No reply from the server. Check the list before trying again.");
        refresh();
      } else if (err instanceof NetworkError) {
        showResFormError("Couldn't reach the server. Check the Wi-Fi and try again.");
      } else {
        showResFormError("Something went wrong. Please try again.");
      }
    } finally {
      setResBusy(false);
    }
  }

  // --- seat / no-show --------------------------------------------------------

  function confirmNoShow(entry, kind) {
    const text = kind === "waitlist"
      ? `${entry.name} (party of ${entry.party_size}) will be removed from the list and texted that their table was released.`
      : `${entry.name}'s ${entry.local_time} reservation (party of ${entry.party_size}) will be marked as a no-show.`;
    if (typeof els.dialog.showModal !== "function") {
      return Promise.resolve(window.confirm(`Mark as no-show?\n\n${text}`));
    }
    els.confirmBody.textContent = text;
    return new Promise((resolve) => {
      els.dialog.addEventListener(
        "close",
        () => resolve(els.dialog.returnValue === "ok"),
        { once: true },
      );
      els.dialog.returnValue = "";
      els.dialog.showModal();
    });
  }

  // kind: "waitlist" or "reservations" (matches the API path and the state key)
  async function onRowAction(ev, kind) {
    const btn = ev.target.closest("button[data-action]");
    if (!btn) return;
    const id = Number(btn.closest(".row").dataset.id);
    const listKey = kind === "waitlist" ? "entries" : "reservations";
    const entry = state[listKey].find((e) => e.id === id);
    const busyKey = `${kind}:${id}`;
    if (!entry || state.busy.has(busyKey)) return;
    const action = btn.dataset.action;
    const texts = kind === "waitlist" ? " · text sent" : "";

    if (action === "no-show" && !(await confirmNoShow(entry, kind))) return;

    const drop = () => {
      state[listKey] = state[listKey].filter((e) => e.id !== id);
      saveSnapshot();
    };
    state.busy.add(busyKey);
    render();
    try {
      await api("PUT", `/api/${kind}/${id}/${action}`);
      drop();
      toast(action === "seat"
        ? `Seated ${entry.name}${texts}`
        : `${entry.name} marked no-show${texts}`);
    } catch (err) {
      if (err instanceof HttpError && (err.status === 409 || err.status === 404)) {
        drop();
        toast(`${entry.name} was already updated on another device.`);
      } else if (err instanceof NetworkError) {
        toast(`Couldn't reach the server. ${entry.name} is unchanged — try again.`, true);
      } else {
        toast("Something went wrong. Please try again.", true);
      }
    } finally {
      state.busy.delete(busyKey);
      render();
      refresh();
    }
  }

  // --- wire up ---------------------------------------------------------------

  document.querySelectorAll(".loc-btn").forEach((b) => {
    b.addEventListener("click", () => setLocation(b.dataset.location));
  });
  document.querySelectorAll(".step").forEach((b) => {
    b.addEventListener("click", () => {
      const input = $(b.dataset.target);
      input.value = clampParty(Number(input.value) + Number(b.dataset.step));
    });
  });
  document.querySelectorAll(".chip").forEach((c) => {
    c.addEventListener("click", () => {
      els.wait.value = c.dataset.wait;
      selectWaitChip();
    });
  });
  els.wait.addEventListener("input", selectWaitChip);
  els.form.addEventListener("submit", onSubmit);
  document.querySelector(".lock-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const form = ev.currentTarget;
    await forgetSaved();
    form.submit();
  });
  els.resForm.addEventListener("submit", onResSubmit);
  els.rDate.value = todayLocal();
  els.rDate.min = todayLocal();
  els.queue.addEventListener("click", (ev) => onRowAction(ev, "waitlist"));
  els.resList.addEventListener("click", (ev) => onRowAction(ev, "reservations"));
  document.querySelectorAll(".view-btn").forEach((b) => {
    b.addEventListener("click", () => setView(b.dataset.view));
  });

  // Refresh right away when the tablet wakes up or Wi-Fi comes back.
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") refresh();
  });
  window.addEventListener("online", refresh);
  window.addEventListener("offline", () => setOnline(false));
  setInterval(() => { render(); updateSyncLabel(); }, TICK_MS);

  // Show the saved list at once (it's replaced as soon as the server answers).
  loadSnapshot();
  setLocation(state.location);
  setView(state.view);
  selectWaitChip();
  refresh();

  // Lets this page open with no connection at all (e.g. the tablet restarted during an
  // outage). Browsers only allow this over HTTPS or on localhost; elsewhere it's skipped.
  if ("serviceWorker" in navigator && window.isSecureContext) {
    navigator.serviceWorker.register("/host-sw.js", { scope: "/host" }).catch(() => {});
  }
})();
