"""Exercise the actual local browser console against a live test API."""
import os
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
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
                capture=os.environ.get("ACTVERN_DEMO_CAPTURE")
                if capture:
                    Path(capture).mkdir(parents=True,exist_ok=True)
                context=browser.new_context(viewport={"width":1200,"height":900},**({"record_video_dir":capture,"record_video_size":{"width":1200,"height":900}} if capture else {}))
                page=context.new_page()
                def scene(name):
                    if capture:
                        page.screenshot(path=str(Path(capture)/(name+".png")),full_page=True)
                        page.wait_for_timeout(1600)
                errors=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                page.goto("http://127.0.0.1:8765/demo")
                page.locator("#admin").fill(token)
                page.get_by_role("button",name="Create workspace & agent").click()
                page.get_by_role("button",name="Read record").click()
                page.wait_for_function("document.querySelector('#result').textContent.includes('executed')")
                scene("01-allowed-read")
                page.get_by_role("button",name="Update record").click()
                page.wait_for_function("document.querySelector('#result').textContent.includes('pending')")
                scene("02-pending-approval")
                page.get_by_role("button",name="Approve",exact=True).click()
                page.wait_for_function("document.querySelector('#result').textContent.includes('executed')")
                assert "inactive" in page.locator("#result").inner_text()
                scene("03-approved-update")
                page.get_by_role("button",name="Delete record").click()
                page.wait_for_function("document.querySelector('#result').textContent.includes('denied')")
                page.wait_for_function("document.querySelector('#auditList').textContent.includes('tool.executed')")
                scene("04-delete-denied")
                page.locator("#admin").fill(token)
                page.get_by_role("button",name="Create workspace & agent").click()
                page.wait_for_function("document.querySelector('#notice').textContent.includes('Ready to test')")
                page.get_by_role("button",name="Read record").click()
                page.wait_for_function("document.querySelector('#result').textContent.includes('executed')")
                assert '"status": "active"' in page.locator("#result").inner_text()
                scene("05-isolated-second-workspace")
                assert not errors,errors
                context.close()
                browser.close()
            print("Browser smoke passed: workspace, credentials, read, approval, delete denial, audit.")
        finally:
            process.terminate()
            process.wait(timeout=10)

if __name__=="__main__":
    main()
