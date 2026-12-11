# Vendored front-end libraries

The board needs no third-party JavaScript. `app.js` does the live updates (EventSource and
`fetch` polling), the sensitive-data check and the To do drag and drop with the browser's
own APIs, so the app works offline and with no CDN.

The spec lists HTMX (1.9.x) and SortableJS (1.15.x) with a local fallback copy in this
folder. They were not fetched, because that needs a download this build did not make. To
use them later, save pinned copies here (`htmx.min.js`, `htmx-sse.js`, `Sortable.min.js`)
and load them from `base.html`; the server already returns HTML fragments (`/scan`) and
JSON deltas that either approach can use.

HTML5 drag and drop does not fire on touch screens; on a phone the To do order can be
changed through `POST /tickets/{key}/priority`.
