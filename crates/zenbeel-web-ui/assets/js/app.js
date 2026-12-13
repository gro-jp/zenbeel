// SPDX-License-Identifier: MIT OR Apache-2.0
const originalFetch = window.fetch.bind(window);
const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || '';
const randomHex = length => Array.from(crypto.getRandomValues(new Uint8Array(length)), b => b.toString(16).padStart(2, '0')).join('');
let session;
try { session = sessionStorage.getItem('zenbeel.session') || crypto.randomUUID(); sessionStorage.setItem('zenbeel.session', session); }
catch { session = crypto.randomUUID(); }
const nanos = () => String(BigInt(Date.now()) * 1000000n);
function report(name, traceId, spanId, start, end, route = '/', parentId = undefined) {
  originalFetch('/api/v1/rum', { method: 'POST', headers: { 'content-type': 'application/json', 'x-zenbeel-csrf': csrf() },
    body: JSON.stringify({ name, trace_id: traceId, span_id: spanId, session, start, end, route, parent_id: parentId }), keepalive: true }).catch(() => {});
}
window.fetch = async (input, options = {}) => {
  const url = new URL(typeof input === 'string' || input instanceof URL ? input : input.url, location.href);
  if (url.origin !== location.origin || url.pathname === '/api/v1/rum') return originalFetch(input, options);
  const traceId = randomHex(16), spanId = randomHex(8), start = nanos();
  const headers = new Headers(options.headers || (input instanceof Request ? input.headers : undefined));
  headers.set('traceparent', `00-${traceId}-${spanId}-01`);
  headers.set('baggage', `rum.sessionId=${session},session.id=${session}`);
  headers.set('x-zenbeel-csrf', csrf());
  try { return await originalFetch(input, { ...options, headers }); }
  finally { report('browser.request', traceId, spanId, start, nanos(), url.pathname.replace(/[0-9a-f]{8}-[0-9a-f-]{27,}/gi, '{id}')); }
};
function feedback(message, error = false) {
  const element = document.getElementById('feedback');
  if (element) { element.textContent = message; element.classList.toggle('error', error); }
}
document.addEventListener('click', async event => {
  const button = event.target.closest('[data-dialog],[data-close],[data-upload],[data-download]');
  if (!button) return;
  if (button.hasAttribute('data-dialog')) document.getElementById(button.dataset.dialog)?.showModal();
  if (button.hasAttribute('data-close')) button.closest('dialog')?.close();
  if (button.hasAttribute('data-upload')) document.getElementById('upload-file')?.click();
  if (button.hasAttribute('data-download')) {
    event.preventDefault();
    try {
      const response = await fetch(button.href);
      if (!response.ok) throw new Error('This file could not be downloaded. Please try again.');
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a'); link.href = url; link.download = button.dataset.download;
      document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (error) { feedback(error.message, true); }
  }
});
document.addEventListener('change', event => {
  if (event.target.id === 'upload-file' && event.target.files.length) event.target.form.requestSubmit();
});
document.addEventListener('htmx:response:error', event => {
  let message = 'Something went wrong. Please try again.';
  try { message = JSON.parse(event.detail.ctx.text).error || message; } catch {}
  document.querySelectorAll('dialog[open]').forEach(dialog => dialog.close());
  feedback(message, true);
});
document.addEventListener('htmx:before:swap', event => {
  if (event.detail.ctx.response?.status >= 400) { event.preventDefault(); return; }
  // Close the modal before morphing removes its open attribute and leaves an inert top layer.
  document.querySelectorAll('dialog[open]').forEach(dialog => dialog.close());
  // HTMX 4.0.2 calls its native morph operation outerMorph.
  for (const task of event.detail.tasks || []) {
    if (task.swapSpec?.style === 'morph') task.swapSpec.style = 'outerMorph';
  }
});
document.addEventListener('htmx:after:swap', event => {
  document.querySelectorAll('dialog[open]').forEach(dialog => dialog.close());
  document.querySelectorAll('.row-actions[open]').forEach(details => details.open = false);
  const parent = event.detail.ctx.response?.raw.headers.get('traceparent')?.split('-');
  const now = nanos(); report('browser.htmx.swap', parent?.[1] || randomHex(16), randomHex(8), now, nanos(), '/', parent?.[2]);
});
window.addEventListener('error', () => { const now = nanos(); report('browser.error', randomHex(16), randomHex(8), now, nanos()); });
class UploadDropzone extends HTMLElement {
  connectedCallback() {
    const stop = event => { event.preventDefault(); event.stopPropagation(); };
    this.addEventListener('dragover', event => { stop(event); this.classList.add('dragging'); });
    this.addEventListener('dragleave', () => this.classList.remove('dragging'));
    this.addEventListener('drop', event => {
      stop(event); this.classList.remove('dragging');
      if (event.dataTransfer.files.length !== 1) return feedback('Drop one file at a time.', true);
      const input = document.getElementById('upload-file');
      if (input) { input.files = event.dataTransfer.files; input.form.requestSubmit(); }
    });
  }
}
customElements.define('zb-upload-dropzone', UploadDropzone);
const navigationParent = performance.getEntriesByType('navigation')[0]?.serverTiming?.find(entry => entry.name === 'traceparent')?.description?.split('-');
const now = nanos(); report('browser.navigation', navigationParent?.[1] || randomHex(16), randomHex(8), now, nanos(), '/', navigationParent?.[2]);
