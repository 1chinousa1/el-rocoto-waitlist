// /reserve booking form. Fills the time picker from the restaurant's hours and posts JSON.
// The server re-checks every rule; this only keeps guests from picking impossible times.
"use strict";

(() => {
  const rules = JSON.parse(document.getElementById("rules").textContent);
  const $ = (id) => document.getElementById(id);
  const form = $("reserve-form");
  const dateEl = $("f-date");
  const timeEl = $("f-time");
  const partyEl = $("f-party");
  const bigParty = $("big-party");
  const errorEl = $("form-error");
  const btn = $("submit-btn");

  const toMinutes = (hhmm) => {
    const [h, m] = hhmm.split(":").map(Number);
    return h * 60 + m;
  };
  const pad = (n) => String(n).padStart(2, "0");
  const hhmm = (mins) => `${pad(Math.floor(mins / 60))}:${pad(mins % 60)}`;
  const label = (mins) => {
    const h = Math.floor(mins / 60);
    return `${h % 12 || 12}:${pad(mins % 60)} ${h < 12 ? "AM" : "PM"}`;
  };

  // "YYYY-MM-DD" -> Python weekday (Mon=0), without time-zone surprises.
  function pyWeekday(isoDate) {
    const [y, m, d] = isoDate.split("-").map(Number);
    const jsDay = new Date(Date.UTC(y, m - 1, d)).getUTCDay(); // Sun=0
    return (jsDay + 6) % 7;
  }

  function slotsFor(isoDate) {
    const hours = rules.hours[form.elements.location.value][String(pyWeekday(isoDate))];
    if (!hours) return [];
    let start = toMinutes(hours[0]);
    const end = toMinutes(hours[1]);
    if (isoDate === rules.today) {
      const earliest = toMinutes(rules.nowLocal) + rules.minLeadMinutes;
      while (start < earliest) start += rules.slotMinutes;
    }
    const out = [];
    for (let t = start; t <= end; t += rules.slotMinutes) out.push(t);
    return out;
  }

  function fillTimes() {
    const previous = timeEl.value;
    timeEl.replaceChildren();
    const slots = dateEl.value ? slotsFor(dateEl.value) : [];
    if (!dateEl.value || slots.length === 0) {
      const opt = new Option(dateEl.value ? "No times left this day" : "Pick a date", "");
      timeEl.add(opt);
      timeEl.disabled = true;
      return;
    }
    timeEl.disabled = false;
    for (const mins of slots) timeEl.add(new Option(label(mins), hhmm(mins)));
    // Keep the guest's choice if it's still valid, else default to ~7 PM.
    const wanted = slots.map(hhmm).includes(previous) ? previous
      : hhmm(slots.find((m) => m >= 19 * 60) ?? slots[slots.length - 1]);
    timeEl.value = wanted;
  }

  function onPartyChange() {
    const tooBig = Number(partyEl.value) > rules.maxParty;
    bigParty.hidden = !tooBig;
    btn.disabled = tooBig;
  }

  function showError(msg, field) {
    errorEl.textContent = msg;
    errorEl.hidden = !msg;
    form.querySelectorAll("[aria-invalid]").forEach((f) => f.removeAttribute("aria-invalid"));
    if (field) {
      field.setAttribute("aria-invalid", "true");
      field.focus();
    }
  }

  function firstError(body) {
    const d = body && body.detail;
    if (typeof d === "string") return [d, null];
    if (Array.isArray(d) && d.length) {
      const name = d[0].loc ? d[0].loc[d[0].loc.length - 1] : "";
      const msg = String(d[0].msg || "").replace(/^Value error, /, "");
      return [msg || "Please check the form.", form.elements[name] || null];
    }
    return ["Something went wrong. Please try again.", null];
  }

  async function onSubmit(ev) {
    ev.preventDefault();
    if (btn.disabled) return;
    if (!dateEl.value) return showError("Pick a date.", dateEl);
    if (!timeEl.value) return showError("Pick a time.", timeEl);
    if (!form.elements.name.value.trim()) return showError("Enter your name.", form.elements.name);
    const digits = form.elements.phone.value.replace(/\D/g, "");
    if (digits.length < 10) return showError("Enter your mobile number.", form.elements.phone);
    showError("");

    const payload = {
      location: form.elements.location.value,
      date: dateEl.value,
      time: timeEl.value,
      party_size: Number(partyEl.value),
      name: form.elements.name.value.trim(),
      phone: form.elements.phone.value.trim(),
    };
    btn.disabled = true;
    btn.textContent = "Sending code…";
    try {
      const resp = await fetch("/api/reservations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const body = await resp.json().catch(() => null);
      if (resp.ok) {
        window.location.assign(body.verify_url);
        return;
      }
      showError(...firstError(body));
    } catch (_) {
      showError("We couldn't reach the server. Check your connection and try again.");
    }
    btn.disabled = false;
    btn.textContent = "Text me a code";
  }

  // Default to today if there are times left, else tomorrow.
  dateEl.value = rules.today;
  if (slotsFor(rules.today).length === 0) {
    const [y, m, d] = rules.today.split("-").map(Number);
    const next = new Date(Date.UTC(y, m - 1, d + 1));
    dateEl.value = next.toISOString().slice(0, 10);
  }
  dateEl.addEventListener("change", fillTimes);
  // Hours differ by location (e.g. Saturday opening).
  form.querySelectorAll('input[name="location"]').forEach((r) => {
    r.addEventListener("change", fillTimes);
  });
  partyEl.addEventListener("change", onPartyChange);
  form.addEventListener("submit", onSubmit);
  fillTimes();
  onPartyChange();
})();
