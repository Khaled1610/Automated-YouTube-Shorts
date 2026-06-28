import re
with open('trends.html', encoding='utf-8') as f:
    html = f.read()
matches = re.findall(r'"title":"([^"]+)"', html)
print(list(set(matches))[:20])
