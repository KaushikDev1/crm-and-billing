import os
import secrets
import sqlite3
from pathlib import Path
passphrase = secrets.token_urlsafe(20)
from playwright.sync_api import sync_playwright,expect
with sync_playwright() as p:
    folder = Path(os.environ["TEST_FOLDER"])
    b = p.chromium.launch_persistent_context(folder/"profile", executable_path=os.environ.get("CHROMIUM"),
                                             viewport={"width":1280,"height":900})
    page = b.pages[0]
    expect.set_options(timeout=15000)
    page.set_default_timeout(15000)
    page.goto(os.environ["TEST_URL"] + "/login/")
    page.fill("#id_cafe","demo")
    page.fill("#id_username","demo-owner")
    page.fill("#id_credential",os.environ["DEMO_PASSWORD"])
    page.get_by_text("Continue").click()
    page.on("pageerror", lambda e: print("ERROR",e))
    page.get_by_text("Open POS",exact=True).click()
    page.click("#offlineBtn")
    page.fill("#secret",passphrase)
    page.click("#unlock")
    expect(page.locator("#offlineDialog")).not_to_be_visible()
    session = page.context.new_cdp_session(page)
    manifest = session.send("Page.getAppManifest")
    assert not manifest["errors"], manifest["errors"]
    errors = session.send("Page.getInstallabilityErrors")["installabilityErrors"]
    assert not errors, errors
    session.detach()
    page.context.set_offline(True)
    page.get_by_text("Masala chai",exact=True).click()
    page.fill("#discount","2")
    page.click("#review")
    expect(page.locator("#cash")).to_have_value("48.00")
    page.click("#pay")
    expect(page.locator("#queueList details")).to_have_count(1)
    page.reload()
    page.fill("#offlineUser","demo-owner")
    page.fill("#secret",secrets.token_urlsafe(20))
    page.click("#unlock")
    expect(page.locator("#syncStatus")).to_contain_text("Incorrect")
    page.fill("#secret",passphrase)
    page.click("#unlock")
    expect(page.locator("#offlineDialog")).not_to_be_visible()
    page.get_by_text("Fries",exact=True).click()
    page.click("#review")
    page.click("#pay")
    expect(page.locator("#queueList details")).to_have_count(2)
    def change_price(amount):
        with sqlite3.connect(folder/"demo.db") as db:
            assert db.execute("UPDATE menu_menuitem SET price=? WHERE code='S21'", (amount,)).rowcount == 1
    change_price(65)
    page.context.set_offline(False)
    expect(page.locator("#queueList")).to_contain_text("Pricing changed")
    expect(page.locator("#syncStatus a")).to_have_count(1)
    change_price(50)
    page.locator("#queueList summary").click()
    page.get_by_text("Retry this sale").click()
    expect(page.locator("#queueList details")).to_have_count(0)
    expect(page.locator("#syncStatus a")).to_have_count(1)
    page.locator("#syncStatus a").first.click()
    page.wait_for_url("**/invoice/**")
    with sqlite3.connect(folder/"demo.db") as db:
        assert db.execute("SELECT count(distinct number) FROM billing_bill").fetchone()[0] == 2
    print("PASS installability, conflict review, prepared offline, cash, discount, reload, queue persistence, auto sync + 2 receipts")
    b.close()
