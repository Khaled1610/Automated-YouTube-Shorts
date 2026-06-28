from playwright.sync_api import sync_playwright

def get_trends():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto("https://trends.google.com/trending?geo=EG&hl=en-US", wait_until="networkidle")
        
        # We look for any text inside elements that look like trends. Let's dump all text and inspect
        page.wait_for_timeout(3000) # wait for render
        texts = page.evaluate('''() => {
            return Array.from(document.querySelectorAll('mwc-list-item, div, a')).filter(el => {
                let txt = el.innerText || "";
                return txt.trim().length > 0;
            }).map(el => el.innerText.split('\\n')[0]);
        }''')
        print(set(texts))
        browser.close()

get_trends()
