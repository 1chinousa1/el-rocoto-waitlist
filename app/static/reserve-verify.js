// /reserve/verify/{token}: submit the 6-digit code; on success reload to show the confirmed page.
"use strict";

(() => {
  const form = document.getElementById("verify-form");
  const input = document.getElementById("f-code");
  const errorEl = document.getElementById("form-error");
  const btn = document.getElementById("verify-btn");
  const token = form.dataset.token;

  function showError(msg) {
    errorEl.textContent = msg;
    errorEl.hidden = !msg;
  }

  // Keep digits only (paste-friendly).
  input.addEventListener("input", () => {
    input.value = input.value.replace(/\D/g, "").slice(0, 6);
  });

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (btn.disabled) return;
    if (input.value.length !== 6) {
      showError("Enter the 6-digit code from the text.");
      input.focus();
      return;
    }
    btn.disabled = true;
    btn.textContent = "Checking…";
    try {
      const resp = await fetch(`/api/reservations/${encodeURIComponent(token)}/verify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: input.value }),
      });
      if (resp.ok) {
        window.location.reload();
        return;
      }
      const body = await resp.json().catch(() => null);
      showError((body && typeof body.detail === "string" && body.detail) || "Something went wrong.");
      if ([409, 410, 429].includes(resp.status)) {
        // Hold released: nothing left to try here.
        input.disabled = true;
        btn.textContent = "Hold released";
        return;
      }
      input.select();
    } catch (_) {
      showError("We couldn't reach the server. Check your connection and try again.");
    }
    btn.disabled = false;
    btn.textContent = "Confirm my table";
  });
})();
