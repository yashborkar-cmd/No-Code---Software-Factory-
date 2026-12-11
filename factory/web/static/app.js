/* Progressive enhancement only: every page works without JavaScript. */
(function () {
  'use strict';

  document.addEventListener('click', function (e) {
    var t = e.target.closest('[data-toggle]');
    if (!t) return;
    var el = document.getElementById(t.getAttribute('data-toggle'));
    if (el) el.classList.toggle('hidden');
  });

  function syncSource(select) {
    var form = select.closest('form');
    form.querySelectorAll('[data-source]').forEach(function (el) {
      el.classList.toggle('hidden', el.getAttribute('data-source') !== select.value);
    });
  }
  document.querySelectorAll('[data-source-select]').forEach(function (select) {
    syncSource(select);
    select.addEventListener('change', function () { syncSource(select); });
  });

  /* Sensitive-data check: server-side scan, 500 ms debounce, shown inline. */
  document.querySelectorAll('[data-scan-form]').forEach(function (form) {
    var source = form.querySelector('[data-scan-source]');
    var target = form.querySelector('[data-scan-target]');
    if (!source || !target) return;
    var timer = null;
    function check() {
      var body = new URLSearchParams({ text: source.value });
      fetch('/scan', { method: 'POST', body: body })
        .then(function (r) { return r.text(); })
        .then(function (html) { target.innerHTML = html; })
        .catch(function () { /* the server checks again on submit */ });
    }
    source.addEventListener('input', function () {
      clearTimeout(timer);
      timer = setTimeout(check, 500);
    });
    target.addEventListener('click', function (e) {
      if (e.target.closest('[data-action=edit]')) {
        e.preventDefault();
        target.innerHTML = '';
        source.focus();
      }
    });
  });
})();
