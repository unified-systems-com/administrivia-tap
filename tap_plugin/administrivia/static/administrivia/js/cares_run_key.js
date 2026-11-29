/*
 * CARES Run idempotency key (req-tap-cares-runconfig-web, req-tap-cares-runconfig-concurrency-8).
 *
 * Each Run or Self-test form (marked `data-cares-run-key`) gets one key, minted in the browser the
 * first time the form submits and kept on the form element. A double-click therefore sends the same
 * key twice and run_collection returns the run the first request opened. When the panel re-renders,
 * the new form starts without a key, so a later press is a new request.
 *
 * It uses crypto.getRandomValues rather than crypto.randomUUID because randomUUID needs a secure
 * context, and an operator may reach the box over plain http on a private address.
 */
(function () {
  "use strict";
  if (window.__tapCaresRunKeyInstalled) {
    return;
  }
  window.__tapCaresRunKeyInstalled = true;

  function mintKey() {
    var bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    return Array.prototype.map
      .call(bytes, function (b) {
        return ("0" + b.toString(16)).slice(-2);
      })
      .join("");
  }

  document.addEventListener("htmx:configRequest", function (evt) {
    var elt = evt.detail && evt.detail.elt;
    var form = elt && elt.closest ? elt.closest("form[data-cares-run-key]") : null;
    if (!form) {
      return;
    }
    if (!form.dataset.caresRunKey) {
      form.dataset.caresRunKey = mintKey();
    }
    evt.detail.parameters.idempotency_key = form.dataset.caresRunKey;
  });
})();
