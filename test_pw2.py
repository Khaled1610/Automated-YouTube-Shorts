import json
from playwright.sync_api import sync_playwright

def get_trends():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto("https://trends.google.com/trending?geo=EG&hl=en-US", wait_until="networkidle")
        page.wait_for_timeout(3000)
        
        trends = page.evaluate('''() => {
            let links = document.querySelectorAll("a[href*='explore?q=']");
            let results = [];
            links.forEach(a => {
                let url = new URL(a.href, window.location.origin);
                let q = url.searchParams.get("q");
                if (q) results.push(q);
            });
            return [...new Set(results)];
        }''')
        
        with open('trends.json', 'w', encoding='utf-8') as f:
            json.dump(trends, f, ensure_ascii=False)
            
        browser.close()

get_trends()
