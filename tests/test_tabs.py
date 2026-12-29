"""When the bot is stuck on a job it leaves that page open in a tab for you and works on in another tab."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import config, runner
from playwright.sync_api import sync_playwright

ON = {"stuck_keep_tab": True, "stuck_tabs_max": 2}
bad = []
def check(name, ok):
    if not ok:
        bad.append(name)

with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context()
    parked = []
    a = runner._tidy(ctx, None, parked, ON)                       # first working tab
    check("one tab at the start", ctx.pages == [a])

    check("stuck page is the one that is kept", runner._park(ctx, a, parked) is a)
    w = runner._tidy(ctx, a, parked, ON)                          # stuck tab stays, bot gets a new one
    check("new working tab", w is not a and not a.is_closed() and len(ctx.pages) == 2)

    form = ctx.new_page()                                         # a form that opened in a tab of its own
    check("the form tab is kept, not the listing", runner._park(ctx, w, parked) is form)
    check("working tab goes on", runner._tidy(ctx, w, parked, ON) is w and len(ctx.pages) == 3)

    junk = ctx.new_page()                                         # anything else is closed as before
    runner._tidy(ctx, w, parked, ON)
    check("other tabs are closed", junk.is_closed())

    runner._park(ctx, w, parked)                                  # a third stuck tab: the oldest goes
    w2 = runner._tidy(ctx, w, parked, ON)
    check("oldest stuck tab closed", a.is_closed() and not form.is_closed() and not w.is_closed() and w2 is not w)

    form.close()                                                  # you closed one yourself
    runner._tidy(ctx, w2, parked, ON)
    check("closed tabs are forgotten", parked == [w])

    w3 = runner._tidy(ctx, w2, parked, {"stuck_keep_tab": False})  # setting off: one tab only
    check("setting off closes them", w3 is w2 and ctx.pages == [w2])

    # setting "dashboard_in_bot_window": the dashboard is a tab of the bot's window and stays yours
    runner.DASHBOARD = "about:blank"
    runner.db.log = lambda *a, **k: None     # no user in this test: nothing to write the log to
    runner._open_dashboard(ctx, {"dashboard_in_bot_window": False})
    check("one-window setting off (default): no extra tab", runner._pinned == [] and ctx.pages == [w2] and config.DEFAULT_RUN["dashboard_in_bot_window"] is False)
    runner._open_dashboard(ctx, {"dashboard_in_bot_window": True})
    dash = runner._pinned[0]
    check("setting on: the dashboard opens as a tab", len(ctx.pages) == 2 and not dash.is_closed())
    check("the bot never works in it and never closes it", runner._tidy(ctx, w2, parked, ON) is w2 and not dash.is_closed()
          and runner._tidy(ctx, dash, parked, ON) is not dash and not dash.is_closed())
    stuck = [t for t in ctx.pages if t is not dash][-1]
    check("it is not taken for the tab of a stuck job", runner._park(ctx, stuck, parked) is stuck)
    dash.close()
    runner._tidy(ctx, None, parked, ON)
    check("you closed it: forgotten, not opened again", runner._pinned == [])
    b.close()
for x in bad:
    print("FAIL", x)
if bad:
    raise SystemExit(1)
print("STUCK TABS CORRECT")
