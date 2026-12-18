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
let activePreview;
function clearPreview(dialog = document.getElementById('text-preview')) {
  if (activePreview?.dialog === dialog) { activePreview.controller.abort(); activePreview = undefined; }
  for (const id of ['preview-name', 'preview-meta', 'preview-state', 'preview-content']) {
    const element = dialog?.querySelector('#' + id);
    if (element) element.textContent = '';
  }
}
async function readText(button) {
  const dialog = document.getElementById('text-preview');
  if (!dialog) return;
  clearPreview(dialog);
  const pending = { dialog, controller: new AbortController() };
  activePreview = pending;
  dialog.querySelector('#preview-name').textContent = button.dataset.previewName;
  dialog.querySelector('#preview-state').textContent = 'Loading text…';
  dialog.showModal();
  try {
    const response = await fetch(button.dataset.preview, { headers: { accept: 'application/json' }, signal: pending.controller.signal });
    const preview = await response.json();
    if (activePreview !== pending || !dialog.isConnected || !dialog.open) return;
    if (!response.ok) throw new Error(typeof preview.error === 'string' ? preview.error.slice(0, 400) : 'This text preview is unavailable.');
    if (preview.id !== button.dataset.previewId || typeof preview.name !== 'string' || typeof preview.text !== 'string' ||
        !Number.isInteger(preview.byte_size) || preview.byte_size < 0 || preview.byte_size > 256 * 1024 ||
        new TextEncoder().encode(preview.text).length !== preview.byte_size ||
        /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\ud800-\udfff]/u.test(preview.text)) {
      throw new Error('This text preview could not be verified. Download the original instead.');
    }
    dialog.querySelector('#preview-name').textContent = preview.name;
    dialog.querySelector('#preview-meta').textContent = preview.byte_size + ' bytes · UTF-8';
    dialog.querySelector('#preview-content').textContent = preview.text;
    dialog.querySelector('#preview-state').textContent = preview.text.length ? '' : 'This file is empty.';
  } catch (error) {
    if (activePreview === pending && dialog.isConnected && dialog.open && error.name !== 'AbortError') {
      dialog.querySelector('#preview-state').textContent = error.message || 'This text preview is unavailable.';
    }
  }
}
document.addEventListener('cancel', event => { if (event.target.id === 'text-preview') clearPreview(event.target); }, true);
document.addEventListener('close', event => { if (event.target.id === 'text-preview' && !event.target.open) clearPreview(event.target); }, true);
document.addEventListener('click', async event => {
  const button = event.target.closest('[data-dialog],[data-close],[data-upload],[data-download],[data-preview]');
  if (!button) return;
  if (button.hasAttribute('data-dialog')) document.getElementById(button.dataset.dialog)?.showModal();
  if (button.hasAttribute('data-close')) {
    const dialog = button.closest('dialog');
    if (dialog?.id === 'text-preview') clearPreview(dialog);
    dialog?.close();
  }
  if (button.hasAttribute('data-preview')) await readText(button);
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
  clearPreview();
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
