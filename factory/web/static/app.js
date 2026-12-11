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
})();
