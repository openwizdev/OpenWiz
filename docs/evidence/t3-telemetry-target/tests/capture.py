from base64 import b64decode
from pathlib import Path

folder = Path("docs/evidence/t3-telemetry-target").resolve()
url = (folder / "target.html").as_uri()
tab = new_tab(url)
try:
    for width, height in ((390, 900), (1440, 960)):
        cdp("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
        for state in ("off", "unavailable"):
            goto_url(f"{url}?state={state}")
            wait_for_load()
            layout = js("""(() => {
              const row = document.querySelector('.telemetry');
              const box = row.getBoundingClientRect();
              return {
                width: innerWidth, pageWidth: document.documentElement.scrollWidth,
                pageHeight: document.documentElement.scrollHeight,
                row: [box.left, box.right, box.top, box.bottom],
                switches: [...document.querySelectorAll('[role=switch]:not([hidden])')].map(el =>
                  [el.getAttribute('aria-checked'), el.textContent.trim()]),
                status: row.querySelector('.unavailable:not([hidden])')?.textContent ?? '',
                sections: [...document.querySelectorAll('main h2')].map(el => el.textContent)
              };
            })()""")
            assert layout["width"] == layout["pageWidth"] == width, layout
            assert layout["pageHeight"] <= height, layout
            left, right, top, bottom = layout["row"]
            assert 0 <= left < right <= width and 0 <= top < bottom <= height, layout
            assert layout["sections"] == [
                "Ask Wiz to change anything", "Who does what", "Where agents run", "Usage",
                "Telemetry", "Accounts and keys",
            ], layout
            assert layout["status"] == ("Unavailable" if state == "unavailable" else ""), layout
            assert layout["switches"] == ([["false", "Off"]] if state == "off" else []), layout
            screenshot = cdp("Page.captureScreenshot", format="png")["data"]
            (folder / f"telemetry-{state}-{width}.png").write_bytes(b64decode(screenshot))
            print(f"{width} px {state}: full row visible, page fits, expected controls")
finally:
    close_tab(tab)
