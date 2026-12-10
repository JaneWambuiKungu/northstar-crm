// Small behaviours shared by every page. Kept in this file (not in the
// HTML) so the Content-Security-Policy can forbid inline scripts, which
// blocks most cross-site scripting attacks (see Lesson 10).
(function () {
  // Filters that apply as soon as you change them.
  document.querySelectorAll("select[data-autosubmit]").forEach(function (el) {
    el.addEventListener("change", function () { el.form.submit(); });
  });

  // Whole table rows and board cards that open a page. The first cell holds
  // a real link too, for keyboard and screen-reader users.
  document.addEventListener("click", function (e) {
    var row = e.target.closest("[data-href]");
    if (!row || e.target.closest("a, button, input, select, textarea, form")) return;
    window.location = row.dataset.href;
  });

  // Dialogs: <button data-open="id"> and <button data-close="id">.
  document.addEventListener("click", function (e) {
    var opener = e.target.closest("[data-open]");
    if (opener) document.getElementById(opener.dataset.open).classList.add("open");
    var closer = e.target.closest("[data-close]");
    if (closer) document.getElementById(closer.dataset.close).classList.remove("open");
  });

  // Forms that need a second "are you sure?".
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (!window.confirm(form.dataset.confirm)) e.preventDefault();
    });
  });

  // Deal page: log an activity without leaving the page.
  var logForm = document.getElementById("logForm");
  if (logForm) {
    logForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      var res = await fetch("/api/opportunities/" + logForm.dataset.oppId + "/activity", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": document.querySelector('meta[name="csrf-token"]').content
        },
        body: JSON.stringify({ activity_type: logForm.activity_type.value, notes: logForm.notes.value })
      });
      if (res.ok) window.location.reload();
      else window.alert("Could not log activity. Please try again.");
    });
  }
})();
