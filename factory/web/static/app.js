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

  /* Live board: server-sent events when enabled, otherwise (or if the stream drops)
     polling every 2 s. Both apply the same delta: only the cards that changed. */
  var root = document.getElementById('board-root');
  if (root) initBoard(root);

  function initBoard(root) {
    var project = root.getAttribute('data-project');
    var epic = root.getAttribute('data-epic') || '';
    var last = parseInt(root.getAttribute('data-last-event'), 10) || 0;
    var pending = [];
    root.boardState = { dragging: false };

    function place(card) {
      var holder = document.createElement('div');
      holder.innerHTML = card.html.trim();
      var el = holder.firstElementChild;
      var old = root.querySelector('.card[data-key="' + card.key + '"]');
      if (old) old.remove();
      var body = root.querySelector('.column-body[data-status="' + card.status + '"]');
      if (!body || !el) return;
      var before = null;
      Array.prototype.some.call(body.children, function (c) {
        var pr = parseInt(c.getAttribute('data-priority'), 10);
        var n = parseInt(c.getAttribute('data-num'), 10);
        if (pr > card.priority || (pr === card.priority && n > card.number)) { before = c; return true; }
        return false;
      });
      body.insertBefore(el, before);
    }

    function apply(delta) {
      if (root.boardState.dragging) { pending.push(delta); return; }
      if (delta.last_event_id > last) last = delta.last_event_id;
      root.setAttribute('data-last-event', String(last));
      if (!delta.changed) return;
      delta.cards.forEach(place);
      Object.keys(delta.counts).forEach(function (status) {
        var n = root.querySelector('[data-count-for="' + status + '"]');
        if (n) n.textContent = delta.counts[status];
      });
      var header = document.getElementById('epic-header');
      if (header && delta.epic_header != null) header.innerHTML = delta.epic_header;
      var lane = document.getElementById('needs-you');
      if (lane && delta.needs_you != null) {
        lane.innerHTML = delta.needs_you;
        lane.classList.toggle('hidden', !delta.alerts);
      }
    }
    root.boardState.flush = function () { pending.splice(0).forEach(apply); };

    function url(path) {
      return '/projects/' + encodeURIComponent(project) + path + 'after=' + last +
        '&epic=' + encodeURIComponent(epic);
    }
    function poll() {
      fetch(url('/board?'), { headers: { Accept: 'application/json' }, cache: 'no-store' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) { if (d) apply(d); })
        .catch(function () { /* try again on the next tick */ });
    }
    var timer = null;
    function startPolling() {
      if (timer === null) timer = setInterval(poll, 2000);
    }
    if (root.getAttribute('data-live') === 'sse' && window.EventSource) {
      var source = new EventSource(url('/events?'));
      source.addEventListener('board', function (e) { apply(JSON.parse(e.data)); });
      source.onerror = function () { source.close(); startPolling(); };
    } else {
      startPolling();
    }
  }

  /* Drag and drop (flag drag_drop): reorder cards inside To do only. Other columns are not
     drop targets, and the server refuses anything but a priority change. */
  if (root && root.getAttribute('data-drag') === 'true') initDrag(root);

  function initDrag(root) {
    var body = root.querySelector('.column-body[data-status="todo"]');
    if (!body) return;
    var dragged = null;

    function cardAfter(y) {
      var best = null, bestOffset = Number.NEGATIVE_INFINITY;
      Array.prototype.forEach.call(body.querySelectorAll('.card:not(.dragging)'), function (c) {
        var box = c.getBoundingClientRect();
        var offset = y - box.top - box.height / 2;
        if (offset < 0 && offset > bestOffset) { bestOffset = offset; best = c; }
      });
      return best;
    }

    root.addEventListener('dragstart', function (e) {
      var card = e.target.closest && e.target.closest('.card[draggable="true"]');
      if (!card || card.parentNode !== body) return;
      dragged = card;
      card.classList.add('dragging');
      root.boardState.dragging = true;
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', card.getAttribute('data-key'));
    });
    body.addEventListener('dragover', function (e) {
      if (!dragged) return;
      e.preventDefault();
      var next = cardAfter(e.clientY);
      if (next === null) body.appendChild(dragged); else body.insertBefore(dragged, next);
    });
    root.addEventListener('dragend', function () {
      if (!dragged) return;
      var card = dragged;
      dragged = null;
      card.classList.remove('dragging');
      var position = Array.prototype.indexOf.call(body.children, card);
      fetch('/tickets/' + encodeURIComponent(card.getAttribute('data-key')) + '/priority', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ position: position })
      }).then(function (r) {
        if (!r.ok) window.location.reload();
      }).catch(function () { window.location.reload(); }).then(function () {
        root.boardState.dragging = false;
        root.boardState.flush();
      });
    });
  }
})();
