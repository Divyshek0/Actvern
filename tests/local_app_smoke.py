"""Simulate operator input only in a disposable local browser test."""
import os

from playwright.sync_api import sync_playwright, expect
from scripts.local_app import dashboard_assets, running


def exercise(session, approve):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, channel=os.environ.get("ACTVERN_TEST_BROWSER"))
        page = browser.new_page()
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        urls = []
        page.on("request", lambda request: urls.append(request.url))
        page.goto(session.origin + "/local")
        page.get_by_label("Pairing code").fill(session.code)
        page.get_by_role("button", name="Open local workspace").click()
        expect(page.get_by_text("Temporary workspace · SQLite")).to_be_visible()
        assert not page.evaluate("localStorage.length + sessionStorage.length")
        page.get_by_role("button", name="Agents").first.click()
        expect(page.get_by_role("checkbox", checked=True)).to_have_count(1)
        page.get_by_role("checkbox", name="customer.update").check()
        page.get_by_role("button", name="Register agent", exact=True).click()
        expect(page.get_by_text("Agent created.")).to_be_visible()
        page.get_by_role("button", name="Playground").first.click()
        page.get_by_label("Action", exact=True).select_option("customer.update")
        run = page.get_by_role("button", name="Run tool request")
        with page.expect_response(session.origin + "/api/audit") as before, page.expect_response(session.origin + "/api/actions") as proposal:
            run.click()
        pending = proposal.value.json()
        assert pending["status"] == "pending" and pending["action"] == "customer.update"
        assert pending["next_status"] == "inactive" and pending["customer_id"] == "demo-001"
        initial = [e["event"] for e in before.value.json() if e["request_id"] == pending["id"]]
        print("Pending audit", pending["id"], initial)
        assert initial == ["policy.evaluated"]
        expect(page.locator("pre").first).to_contain_text("pending")
        page.get_by_role("button", name="View approval inbox").click()
        decision = "Approve" if approve else "Reject"
        status = "executed" if approve else "denied"
        endpoint = session.origin + "/api/approvals/" + pending["id"]
        with page.expect_response(endpoint) as resolution:
            page.get_by_role("button", name=decision, exact=True).first.click()
        response = resolution.value
        assert response.ok and response.request.method == "POST"
        assert response.request.post_data_json == {"approve": approve}
        assert response.json()["id"] == pending["id"] and response.json()["status"] == status
        expect(page.get_by_role("status")).to_have_text("Approval processed." if approve else "Request rejected.")
        with page.expect_response(session.origin + "/api/audit") as audit:
            page.get_by_role("button", name="Refresh", exact=True).click()
        events = [e for e in audit.value.json() if e["request_id"] == pending["id"]]
        names = [e["event"] for e in events]
        print(decision, pending["id"], response.request.post_data_json, status, names, flush=True)
        if approve:
            assert names.count("approval.granted") == names.count("tool.executed") == 1
            assert "approval.denied" not in names
        else:
            assert names.count("approval.denied") == 1 and "tool.executed" not in names
            assert next(e for e in events if e["event"] == "approval.denied")["details"]["reason"] == "rejected"
        expect(page.get_by_text(status, exact=True)).to_be_visible()
        page.get_by_role("button", name="Playground").first.click()
        page.get_by_label("Action", exact=True).select_option("customer.read")
        with page.expect_response(session.origin + "/api/actions") as check:
            run.click()
        row = check.value.json()
        assert row["status"] == "executed" and row["action"] == "customer.read"
        assert row["result"]["status"] == ("inactive" if approve else "active")
        print("Gateway readback", row["result"]["status"])
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.get_by_role("button", name="Stop Actvern").click()
        assert not session.stop.is_set()
        page.once("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="Stop Actvern").click()
        expect(page.get_by_text("Shutdown requested")).to_be_visible()
        assert session.stop.is_set() and not errors, errors
        assert all(url.startswith(session.origin + "/") and session.code not in url for url in urls)
        page.close()
        browser.close()
    print("Simulated operator test passed.")


def recovery(session):
    """Simulated transport failures against a real disposable gateway."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, channel=os.environ.get("ACTVERN_TEST_BROWSER"))
        page = browser.new_page()
        page.set_default_timeout(15000)
        origin = session.origin
        calls = []
        page.on("request", lambda request: calls.append(request.url))
        page.clock.install()
        page.route(origin + "/api/workspace", lambda route: route.abort(), times=1)
        page.goto(origin + "/local")
        page.get_by_label("Pairing code").fill(session.code)
        page.get_by_role("button", name="Open local workspace").click()
        page.get_by_role("button", name="Retry workspace load").click()
        page.get_by_role("button", name="Agents").first.click()
        assert calls.count(origin + "/api/local/pair") == 1
        page.get_by_role("checkbox", name="customer.update").check()
        page.get_by_role("button", name="Register agent", exact=True).click()
        expect(page.get_by_text("Agent created.")).to_be_visible()
        page.get_by_role("button", name="Playground").first.click()
        action = page.get_by_label("Action", exact=True)
        action.select_option("customer.update")
        saved = {}

        def lose_reply(route):
            saved["intent"] = route.request.post_data_json
            saved["row"] = route.fetch(max_retries=0).json()
            route.abort()

        page.route(origin + "/api/actions", lose_reply, times=1)
        run = page.get_by_role("button", name="Run tool request")
        run.click()
        lookup = page.get_by_role("button", name="Check original request")
        expect(lookup).to_be_visible()
        assert saved["row"]["status"] == "pending"
        action.select_option("customer.read")
        expect(run).to_be_disabled()
        page.route(origin + "/api/actions/lookup", lambda route: route.fulfill(json={"record": None}), times=1)
        lookup.click()
        expect(page.get_by_text("No matching record", exact=False)).to_be_visible()
        expect(run).to_be_disabled()
        with page.expect_response(origin + "/api/actions/lookup") as response:
            lookup.click()
        assert response.value.request.post_data_json == saved["intent"]
        expect(page.locator("pre").first).to_contain_text(saved["row"]["id"])
        expect(run).to_be_enabled()
        assert calls.count(origin + "/api/actions") == 1
        page.get_by_role("button", name="View approval inbox").click()
        expect(page.get_by_text("1 pending", exact=False)).to_be_visible()
        # Exercise the client-side deadline separately from the gateway's clock.
        page.clock.fast_forward(301000)
        expect(page.get_by_role("button", name="Approve", exact=True)).to_be_disabled()
        expect(page.get_by_text("Expired", exact=True)).to_be_visible()
        endpoint = origin + "/api/approvals/" + saved["row"]["id"]
        page.route(endpoint, lose_reply, times=1)
        page.get_by_role("button", name="Reject", exact=True).click()
        expect(page.get_by_text("Decision response unavailable", exact=False)).to_be_visible()
        expect(page.get_by_text("denied", exact=True)).to_be_visible()
        assert saved["row"]["status"] == "denied" and calls.count(endpoint) == 1
        page.get_by_role("button", name="View trace").click()
        expect(page.get_by_role("heading", name="Audit trail")).to_be_visible()
        expect(page.get_by_text("approval.denied", exact=True)).to_be_visible()
        expect(page.get_by_text("agent.registered", exact=True)).to_have_count(0)
        assert not page.evaluate("localStorage.length + sessionStorage.length")
        browser.close()
    print("Recovered dashboard, tool request and decision without repeating mutations.")


if __name__ == "__main__":
    with running(assets=dashboard_assets()) as session:
        recovery(session)
    for choice in (False, True):
        with running(assets=dashboard_assets()) as session:
            exercise(session, choice)
