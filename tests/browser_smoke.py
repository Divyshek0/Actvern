"""Exercise the actual local browser console against a live test API."""
import os
import subprocess
import tempfile
import time
import urllib.request
from playwright.sync_api import sync_playwright

def main():
    token="synthetic-browser-test-bootstrap-token"
    with tempfile.TemporaryDirectory() as directory:
        env={**os.environ,"ACP_ADMIN_TOKEN":token,"ACP_DB":directory+"/demo.sqlite3"}
        env.pop("ACP_DATABASE_URL",None)
        process=subprocess.Popen(["python","-m","uvicorn","app.main:from_environment","--factory",
                                  "--host","127.0.0.1","--port","8765"],env=env)
        try:
            for _ in range(100):
                try:
                    urllib.request.urlopen("http://127.0.0.1:8765/health",timeout=.3)
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError("API failed to start")
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(headless=True)
                page=browser.new_page(viewport={"width":1200,"height":900})
                errors=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                page.goto("http://127.0.0.1:8765/")
                page.locator("#admin").fill(token)
                page.get_by_role("button",name="Create workspace & agent").click()
                page.get_by_role("button",name="Read record").click()
                page.wait_for_function("document.querySelector('#result').textContent.includes('executed')")
                page.get_by_role("button",name="Update record").click()
                page.wait_for_function("document.querySelector('#result').textContent.includes('pending')")
                page.get_by_role("button",name="Approve",exact=True).click()
                page.wait_for_function("document.querySelector('#result').textContent.includes('executed')")
                assert "inactive" in page.locator("#result").inner_text()
                page.get_by_role("button",name="Delete record").click()
                page.wait_for_function("document.querySelector('#result').textContent.includes('denied')")
                page.wait_for_function("document.querySelector('#auditList').textContent.includes('tool.executed')")
                assert not errors,errors
                browser.close()
            print("Browser smoke passed: workspace, credentials, read, approval, delete denial, audit.")
        finally:
            process.terminate()
            process.wait(timeout=10)

if __name__=="__main__":
    main()
