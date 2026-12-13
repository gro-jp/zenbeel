# SPDX-License-Identifier: MIT OR Apache-2.0
"""Real browser acceptance tests against a running Zenbeel instance."""
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from playwright.sync_api import sync_playwright, expect

BASE = os.environ.get('ZENBEEL_BASE_URL', 'http://127.0.0.1:7140')

class LibraryBrowserTests(unittest.TestCase):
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
