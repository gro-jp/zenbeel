# SPDX-License-Identifier: MIT OR Apache-2.0
"""Real browser acceptance tests against a running Zenbeel instance."""
import os
import json
from pathlib import Path
import tempfile
import unittest
import uuid
from playwright.sync_api import sync_playwright, expect

BASE = os.environ.get('ZENBEEL_BASE_URL', 'http://127.0.0.1:7140')

class LibraryBrowserTests(unittest.TestCase):
    def test_text_previews_are_literal_bounded_and_cleared_on_close(self):
        with sync_playwright() as playwright:
            for engine in os.environ.get('ZENBEEL_BROWSERS', 'chromium,firefox,webkit').split(','):
                with self.subTest(engine=engine):
                    options = {'channel': 'chromium'} if engine == 'chromium' else {}
                    browser = getattr(playwright, engine).launch(**options)
                    context = browser.new_context(viewport={'width': 390, 'height': 844})
                    page = context.new_page()
                    errors = []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    csrf = context.request.get(BASE + '/api/v1/session').json()['csrf']
                    original = '家族 🦀\n\t<em>literal text</em>\r\nEnd.'
                    cases = [('text', original.encode(), None), ('empty', b'', None),
                             ('binary', b'\0\xff', 'UTF-8'), ('large', b'a' * (256 * 1024 + 1), '256 KiB')]
                    for label, payload, error in cases:
                        name = 'Preview-' + uuid.uuid4().hex[:8] + '-' + label + '.txt'
                        response = context.request.post(BASE + '/api/v1/files',
                            headers={'X-Zenbeel-CSRF': csrf, 'Accept': 'application/json'},
                            multipart={'file': {'name': name, 'mimeType': 'text/plain', 'buffer': payload}})
                        self.assertEqual(response.status, 200)
                        item = response.json()
                        page.goto(BASE + '/?q=' + name)
                        row = page.locator('tbody tr').filter(has_text=name)
                        row.locator('summary').click()
                        row.get_by_role('button', name='Read text', exact=True).click()
                        dialog = page.get_by_role('dialog', name='Text preview', exact=True)
                        expect(dialog).to_be_visible()
                        if error:
                            expect(dialog.locator('#preview-state')).to_contain_text(error)
                            expect(dialog.locator('#preview-content')).to_have_text('')
                        else:
                            expect(dialog.locator('#preview-name')).to_have_text(name)
                            expect(dialog.locator('#preview-content')).to_have_text(payload.decode(), use_inner_text=False)
                            self.assertEqual(dialog.locator('#preview-content').text_content(), payload.decode())
                            self.assertEqual(dialog.locator('#preview-content em').count(), 0)
                            if not payload: expect(dialog.locator('#preview-state')).to_have_text('This file is empty.')
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), 390)
                        page.keyboard.press('Escape')
                        expect(dialog).not_to_be_visible()
                        expect(page.locator('#preview-content')).to_have_text('')
                        if label == 'text':
                            endpoint = BASE + '/files/' + item['id'] + '/preview'
                            invalid = {'id': item['id'], 'name': name, 'byte_size': 3, 'text': '\ud800'}
                            page.route(endpoint, lambda route: route.fulfill(
                                status=200, content_type='application/json', body=json.dumps(invalid)))
                            row.get_by_role('button', name='Read text', exact=True).click()
                            expect(dialog.locator('#preview-state')).to_contain_text('could not be verified')
                            expect(dialog.locator('#preview-content')).to_have_text('')
                            page.keyboard.press('Escape')
                            page.unroute(endpoint)

                            # Model a completed response whose callback arrives after closing.
                            page.evaluate("""() => {
                              window.previewOriginalFetch = window.fetch;
                              window.fetch = (input, options) => String(input).endsWith('/preview')
                                ? new Promise(resolve => { window.finishPreview = resolve; })
                                : window.previewOriginalFetch(input, options);
                            }""")
                            row.get_by_role('button', name='Read text', exact=True).click()
                            expect(dialog.locator('#preview-state')).to_have_text('Loading text…')
                            page.keyboard.press('Escape')
                            page.evaluate("""async preview => {
                              window.finishPreview(new Response(JSON.stringify(preview), {status: 200}));
                              await new Promise(resolve => requestAnimationFrame(resolve));
                              window.fetch = window.previewOriginalFetch;
                              delete window.previewOriginalFetch; delete window.finishPreview;
                            }""", {'id': item['id'], 'name': name, 'byte_size': 4, 'text': 'late'})
                            expect(dialog).not_to_be_visible()
                            expect(page.locator('#preview-content')).to_have_text('')
                        self.assertEqual(context.request.get(BASE + '/files/' + item['id'] + '/download').body(), payload)
                        self.assertEqual(context.request.post(BASE + '/items/' + item['id'] + '/trash',
                            headers={'X-Zenbeel-CSRF': csrf, 'Accept': 'application/json'}, form={'csrf': csrf}).status, 200)
                        page.goto(BASE + '/?trash=true&q=' + name)
                        expect(page.locator('tbody tr').filter(has_text=name).get_by_role('button', name='Read text')).to_have_count(0)
                    self.assertEqual(errors, [])
                    context.close()
                    browser.close()

    def test_file_lifecycle_in_all_engines(self):
        with sync_playwright() as playwright:
            for engine in os.environ.get('ZENBEEL_BROWSERS', 'chromium,firefox,webkit').split(','):
                with self.subTest(engine=engine):
                    # Exercise the full Chromium engine in its supported headless
                    # mode; the separate headless-shell binary crashes on ARM CI.
                    options = {'channel': 'chromium'} if engine == 'chromium' else {}
                    browser = getattr(playwright, engine).launch(**options)
                    context = browser.new_context(accept_downloads=True, viewport={'width': 1400, 'height': 950})
                    page = context.new_page()
                    errors = []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.on('console', lambda message: errors.append(message.text) if message.type == 'error' else None)
                    suffix = uuid.uuid4().hex[:10]
                    folder = f'Browser {suffix}'
                    filename = f'notes-{suffix}.txt'
                    renamed = f'renamed-{suffix}.txt'
                    page.goto(BASE)
                    expect(page.get_by_role('heading', name='Your library', exact=True)).to_be_visible()
                    page.get_by_role('button', name='New folder', exact=True).click()
                    page.get_by_label('Folder name', exact=True).fill(folder)
                    page.get_by_role('button', name='Create folder', exact=True).click()
                    row = page.locator('tbody tr').filter(has=page.get_by_role('link', name=folder, exact=True))
                    expect(row).to_be_visible()
                    row.get_by_role('link', name=folder, exact=True).click()
                    expect(page.get_by_role('heading', name=folder, exact=True)).to_be_visible()
                    payload = b'A real browser upload.\nNo private data.\n'
                    page.locator('#upload-file').set_input_files({'name': filename, 'mimeType': 'text/plain', 'buffer': payload})
                    row = page.locator('tbody tr').filter(has_text=filename)
                    expect(row).to_be_visible()
                    with page.expect_download() as pending:
                        row.get_by_role('link', name=filename, exact=True).click()
                    download = pending.value
                    assert Path(download.path()).read_bytes() == payload
                    row.locator('summary').click()
                    row.get_by_label('File name', exact=True).fill(renamed)
                    row.get_by_role('button', name='Save name', exact=True).click()
                    row = page.locator('tbody tr').filter(has_text=renamed)
                    expect(row).to_be_visible()
                    row.locator('summary').click()
                    row.get_by_label('Move to', exact=True).select_option('')
                    row.get_by_role('button', name='Move file', exact=True).click()
                    expect(page.locator('tbody tr').filter(has_text=renamed)).to_have_count(0)
                    page.get_by_role('navigation', name='Library').get_by_role('link', name='Library').click()
                    expect(page.get_by_role('heading', name='Your library', exact=True)).to_be_visible()
                    page.get_by_label('Search files', exact=True).fill(suffix)
                    page.get_by_label('Search files', exact=True).press('Enter')
                    expect(page.get_by_role('heading', name='Search results', exact=True)).to_be_visible()
                    row = page.locator('tbody tr').filter(has_text=renamed)
                    expect(row).to_be_visible()
                    row.locator('summary').click()
                    row.get_by_role('button', name='Move to Trash', exact=True).click()
                    expect(page.locator('tbody tr').filter(has_text=renamed)).to_have_count(0)
                    page.get_by_role('link', name='Trash', exact=False).first.click()
                    expect(page.get_by_role('heading', name='Trash', exact=True)).to_be_visible()
                    row = page.locator('tbody tr').filter(has_text=renamed)
                    expect(row).to_be_visible()
                    row.get_by_role('button', name='Restore', exact=True).click()
                    expect(page.locator('tbody tr').filter(has_text=renamed)).to_have_count(0)
                    page.get_by_role('navigation', name='Library').get_by_role('link', name='Library').click()
                    expect(page.get_by_role('heading', name='Your library', exact=True)).to_be_visible()
                    page.get_by_label('Search files', exact=True).fill(renamed)
                    page.get_by_label('Search files', exact=True).press('Enter')
                    expect(page.get_by_role('heading', name='Search results', exact=True)).to_be_visible()
                    expect(page.locator('tbody tr').filter(has_text=renamed)).to_be_visible()
                    page.set_viewport_size({'width': 390, 'height': 844})
                    self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), 390)
                    page.wait_for_timeout(600)
                    self.assertEqual(errors, [], f'{engine} browser errors')
                    output = Path(os.environ.get('ZENBEEL_TEST_ARTIFACTS', 'artifacts/browser'))
                    output.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(output / f'{engine}-mobile.png'), full_page=True)
                    context.close()
                    browser.close()

if __name__ == '__main__':
    unittest.main()
