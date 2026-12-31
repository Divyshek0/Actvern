"""Verify the compiled React console against the real local HTTP API."""
import multiprocessing
import os,tempfile,time,urllib.request,json
from pathlib import Path
from playwright.sync_api import sync_playwright

def serve(env):
    import uvicorn
    os.environ.clear()
    os.environ.update(env)
    uvicorn.run("app.main:from_environment", factory=True, host="127.0.0.1", port=8766, app_dir=".")


def main():
    token="synthetic-react-test-bootstrap-token-32"
    capture=os.environ.get("ACTVERN_REACT_CAPTURE")
    if capture:Path(capture).mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        env={**os.environ,"ACP_ADMIN_TOKEN":token,"ACP_DB":directory+"/demo.sqlite3"}
        for key in ("ACP_DATABASE_URL","ACTVERN_MODEL_API_KEY","ACTVERN_MODEL_NAME","ACTVERN_OIDC_ISSUER","ACTVERN_OIDC_AUDIENCE","ACTVERN_OIDC_JWKS_URL","ACTVERN_OIDC_CLIENT_ID"):env.pop(key,None)
        process=multiprocessing.Process(target=serve, args=(env,))
        process.start()
        try:
            for _ in range(100):
                try:urllib.request.urlopen("http://127.0.0.1:8766/health",timeout=.3);break
                except OSError:time.sleep(.1)
            else:raise RuntimeError("API failed to start")
            with sync_playwright() as p:
                browser=p.chromium.launch(headless=True, channel=os.environ.get("ACTVERN_TEST_BROWSER"))
                context=browser.new_context(viewport={"width":1300,"height":950},**({"record_video_dir":capture,"record_video_size":{"width":1300,"height":950}} if capture else {}))
                page=context.new_page();errors=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                def scene(name):
                    if capture:
                        page.screenshot(path=str(Path(capture)/(name+".png")),full_page=True)
                        page.wait_for_timeout(1400)
                page.goto("http://127.0.0.1:8766/")
                page.get_by_label("Bootstrap credential").fill(token)
                page.get_by_role("button",name="Create workspace",exact=True).click()
                page.get_by_role("heading",name="Workspace overview").wait_for()
                page.get_by_text("Database ready",exact=True).wait_for()
                page.get_by_label("Tool requests per minute").fill("40")
                page.get_by_role("button",name="Save usage limits").click()
                page.get_by_text("Runtime controls saved.",exact=True).wait_for()
                page.get_by_role("button",name="Emergency pause").click()
                page.get_by_role("button",name="Resume execution").wait_for()
                page.get_by_role("button",name="Check local file activity").click()
                page.get_by_text("0 active file calls on worker",exact=False).wait_for()
                scene("01a-runtime-paused")
                page.get_by_role("button",name="Resume execution").click()
                page.get_by_role("button",name="Emergency pause").wait_for()
                page.get_by_role("button",name="Check local file activity").wait_for(state="hidden")
                scene("01-overview")
                page.get_by_role("button",name="Agents",exact=False).first.click()
                page.get_by_role("heading",name="Agent registry").wait_for()
                page.get_by_role("button",name="Register agent",exact=True).click()
                page.get_by_text("Agent created.",exact=False).wait_for()
                scene("02-agent-registry")
                page.get_by_role("button",name="Playground",exact=False).first.click()
                page.get_by_role("heading",name="Agent playground").wait_for()
                page.get_by_role("button",name="Discover permitted tools").click()
                page.get_by_text("Current agent tool catalog loaded.",exact=True).wait_for()
                page.get_by_text("customer_read",exact=True).wait_for()
                scene("02a-tool-discovery")
                page.get_by_role("button",name="Run tool request").click()
                page.wait_for_function("document.querySelector('pre').textContent.includes('executed')")
                scene("03-allowed-read")
                page.get_by_label("Action",exact=True).select_option("customer.update")
                page.get_by_role("button",name="Run tool request").click()
                page.wait_for_function("document.querySelector('pre').textContent.includes('pending')")
                scene("04-awaiting-approval")
                page.get_by_role("button",name="View approval inbox").click()
                page.get_by_role("button",name="Approve",exact=True).first.click()
                page.get_by_text("Approval processed.",exact=True).wait_for()
                scene("05-approved")
                page.get_by_role("button",name="Playground",exact=False).first.click()
                page.get_by_label("Action",exact=True).select_option("customer.delete")
                page.get_by_role("button",name="Run tool request").click()
                page.wait_for_function("document.querySelector('pre').textContent.includes('denied')")
                scene("06-delete-denied")
                page.get_by_label("Action",exact=True).select_option("math.calculate")
                page.get_by_role("button",name="Run tool request").click()
                page.wait_for_function("document.querySelector('pre').textContent.includes('\"result\": 5')")
                scene("07-real-calculator")
                page.get_by_role("button",name="Audit",exact=False).first.click()
                page.get_by_text("approval.granted",exact=True).wait_for()
                page.get_by_label("Event type").fill("approval.granted")
                page.get_by_role("button",name="Search audit").click()
                page.get_by_text("Audit search loaded.",exact=True).wait_for()
                assert page.get_by_text("approval.granted",exact=True).count()==1
                assert page.get_by_text("tool.executed",exact=True).count()==0
                page.get_by_role("button",name="Show signing fingerprint").click()
                page.get_by_text("Trusted signing fingerprint (record separately):",exact=False).wait_for()
                with page.expect_download() as download:
                    page.get_by_role("button",name="Export signed evidence").click()
                downloaded=download.value
                evidence=json.loads(Path(downloaded.path()).read_text(encoding="utf-8"))
                assert evidence["manifest"]["event_count"]==1
                assert evidence["manifest"]["events"][0]["event"]=="approval.granted"
                assert evidence["key"]["fingerprint"]==evidence["manifest"]["key_fingerprint"]
                scene("08-audit-search")
                page.get_by_role("button",name="Clear search").click()
                scene("08-audit")
                page.get_by_role("button",name="Policies",exact=False).first.click()
                page.get_by_role("heading",name="Policy studio").wait_for()
                page.get_by_label("Policy math.calculate",exact=True).select_option("deny")
                page.get_by_role("button",name="Preview policy changes").click()
                page.get_by_text("Simulation finished. No tools executed.",exact=True).wait_for()
                page.get_by_role("row").filter(has_text="math.calculate").get_by_role(
                    "button",name="Save candidate as expected").click()
                page.get_by_text("Pass",exact=True).wait_for()
                page.get_by_label("Policy math.calculate",exact=True).select_option("allow")
                page.get_by_role("button",name="Preview policy changes").click()
                page.get_by_text("Fail",exact=True).wait_for()
                page.get_by_label("Policy math.calculate",exact=True).select_option("deny")
                page.get_by_role("button",name="Preview policy changes").click()
                page.get_by_text("Pass",exact=True).wait_for()
                scene("09-policy-preview")
                page.get_by_role("button",name="Publish policy").click()
                page.get_by_text("Policy version published.",exact=True).wait_for()
                scene("10-policy-version")
                page.get_by_role("button",name="Playground",exact=False).first.click()
                page.get_by_label("Action",exact=True).select_option("math.calculate")
                page.get_by_role("button",name="Run tool request").click()
                page.wait_for_function("document.querySelector('pre').textContent.includes('denied')")
                page.get_by_role("button",name="Disconnect",exact=True).click()
                page.get_by_label("Bootstrap credential").fill(token)
                page.get_by_role("button",name="Load saved workspaces").click()
                page.get_by_role("button",name="Recover workspace access").click()
                page.get_by_role("heading",name="Workspace overview").wait_for()
                page.get_by_role("button",name="Audit",exact=False).first.click()
                page.get_by_text("workspace.admin_recovered",exact=True).wait_for()
                scene("11-recovered-workspace")

                assert not errors,errors
                context.close();browser.close()
            print("React browser smoke passed: workspace, registered agent, read, approval, denied delete, actual calculator and audit.")
        finally:
            process.terminate()
            process.join(timeout=10)
            process.close()

if __name__=="__main__":main()
