import json, time
BASE = "http://127.0.0.1:30047/"
D = [("toggle-public-assets", "public-assets-panel"), ("toggle-episode-script", "episode-script-panel"), ("storyboard-columns-toggle", "storyboard-column-choices")]
def val(expr):
    v = js(expr)
    if isinstance(v, dict) and "result" in v: v = v["result"].get("value", v["result"]) if isinstance(v["result"], dict) else v["result"]
    if isinstance(v, str):
        try: return json.loads(v)
        except ValueError: return v
    return v
def wait(expr, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if val(expr) is True: return
        time.sleep(.1)
    raise AssertionError("timeout: " + expr)
def click(sel):
    p = val("JSON.stringify((() => { const e = document.querySelector(%s); if (!e) return null; const r = e.getBoundingClientRect(); return r.width && r.height ? {x: r.left + r.width / 2, y: r.top + r.height / 2} : null; })())" % json.dumps(sel))
    assert p, "no pointer center: " + sel
    click_at_xy(p["x"], p["y"])
def shown(eid):
    return val("(() => { const e = document.getElementById(%s); if (!e) return false; const s = getComputedStyle(e), r = e.getBoundingClientRect(); return s.display !== 'none' && s.visibility !== 'hidden' && s.opacity !== '0' && r.width > 0 && r.height > 0; })()" % json.dumps(eid)) is True
def hidden():
    for t, p in D:
        assert not shown(p), p + " should be hidden"
        assert val("document.getElementById(%s)?.getAttribute('aria-expanded') === 'false'" % json.dumps(t)) is True, t + " should be collapsed"
def exercise():
    hidden()
    for t, p in D:
        click("#" + t)
        wait("document.getElementById(%s)?.getAttribute('aria-expanded') === 'true'" % json.dumps(t))
        assert shown(p), p + " did not open"
        for _, other in D: assert shown(other) == (other == p), other + " is not mutually exclusive"
        click("#" + t)
        wait("document.getElementById(%s)?.getAttribute('aria-expanded') === 'false'" % json.dumps(t))
        assert not shown(p), p + " did not close"
    hidden()
new_tab(BASE)
cdp("Emulation.setDeviceMetricsOverride", width=1440, height=900, deviceScaleFactor=1, mobile=False)
wait_for_load()
wait("document.querySelector('#session-status')?.dataset.state === 'ready'", 15)
exercise()
click('#workspace-nav [data-workspace-target="image"]')
wait("document.querySelector('#workspace-nav [data-workspace-target=\"image\"]')?.getAttribute('aria-current') === 'page'")
hidden()
for t, _ in D: assert not shown(t), t + " should be hidden outside the script workspace"
click('#workspace-nav [data-workspace-target="script"]')
wait("document.querySelector('#workspace-nav [data-workspace-target=\"script\"]')?.getAttribute('aria-current') === 'page'")
exercise()
print("browser storyboard drawers: OK")
