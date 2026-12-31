"""Automated browser tests only. Simulate operator choices in fresh test fixtures."""
import os
import httpx
from pathlib import Path
import tempfile
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from scripts.operator_demo import walkthrough
from app.file_demo import FileDemo


def exercise(browser, choice):
    with tempfile.TemporaryDirectory() as folder, walkthrough(folder) as (url,stop,files,held):
        page = browser.new_page(viewport={"width":1250,"height":900})
        errors = []
        page.on("pageerror",lambda error:errors.append(str(error)))
        page.goto(url)
        page.set_default_timeout(10000)
        expect(page.get_by_role("status")).to_have_text("Pending")
        assert "#operator=" not in page.url
        with httpx.Client(trust_env=False) as client:
            repeat = client.post(page.url+"api/walkthrough/session",
                                 headers={"Authorization":"Bearer "+url.split("#operator=")[1]})
            assert repeat.status_code==403
            assert client.post(page.url+"api/walkthrough/end").status_code==403
            assert client.get(page.url+"api/walkthrough/result").status_code==403
        name = held["tool_args"]["name"]
        output = files.root / name
        assert not output.exists()
        if choice=="approve" and os.environ.get("ACTVERN_REVIEW_CAPTURE"):
            page.screenshot(path=os.environ["ACTVERN_REVIEW_CAPTURE"],full_page=True)
        expect(page.get_by_role("heading",name=name)).to_be_visible()
        assert page.get_by_test_id("proposal").text_content()==held["tool_args"]["content"]
        expect(page.get_by_text("Scripted proposal",exact=False)).to_be_visible()
        expect(page.get_by_text("file.create · pending")).to_be_visible()
        if choice=="reject":
            page.set_viewport_size({"width":390,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.get_by_role("button",name="Reject").click()
            expect(page.get_by_role("status")).to_have_text("Denied")
            expect(page.get_by_text("Output absent from gateway listing")).to_be_visible()
            expect(page.get_by_text("approval.denied",exact=True)).to_be_visible()
            assert not output.exists()
        elif choice=="approve":
            page.get_by_role("button",name="Approve create").click()
            expect(page.get_by_role("status")).to_have_text("Created")
            expect(page.get_by_text("Readback matches the proposal")).to_be_visible()
            expect(page.get_by_text("approval.granted",exact=True)).to_be_visible()
            assert page.locator(".inspection pre").text_content()==output.read_bytes().decode("ascii")
        else:
            original = FileDemo.run
            def interrupted(self,action,args):
                original(self,action,args)
                raise TimeoutError("Test: response lost")
            with patch.object(FileDemo,"run",interrupted):
                page.get_by_role("button",name="Approve create").click()
                expect(page.get_by_role("status")).to_have_text("Outcome unknown")
                expect(page.get_by_text("tool.outcome_unknown",exact=True)).to_be_visible()
            assert output.read_bytes().decode("ascii")==held["tool_args"]["content"]
            page.get_by_role("button",name="Refresh").click()
            expect(page.get_by_text("Outcome unknown · Do not retry")).to_be_visible()
            page.get_by_role("button",name="Inspect recovery").click()
            expect(page.get_by_text("Handler returned without a confirmed outcome.", exact=True)).to_be_visible()
            page.get_by_role("button",name="Record unresolved review").click()
            expect(page.get_by_text("Reviewed, still unresolved", exact=True)).to_be_visible()
            page.get_by_role("button",name="Refresh evidence").click()
            expect(page.get_by_role("button",name="Record unresolved review")).to_have_count(0)
            expect(page.get_by_role("status")).to_have_text("Outcome unknown")
            assert output.read_bytes().decode("ascii")==held["tool_args"]["content"]
            expect(page.get_by_text("Readback matches the proposal")).to_have_count(0)
        expect(page.get_by_role("button",name="Approve create")).to_have_count(0)
        page.get_by_role("button",name="End demo").click()
        expect(page.get_by_text("Demo ended",exact=True)).to_be_visible()
        assert stop.is_set() and not errors,errors
        page.close()
    assert not Path(folder).exists()
    print("Automated operator test passed:",choice)


if __name__=="__main__":
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,channel=os.environ.get("ACTVERN_TEST_BROWSER"))
        for choice in ("approve","reject","interrupted"):
            exercise(browser,choice)
        browser.close()
