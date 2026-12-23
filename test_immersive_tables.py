"""Viewer-specific table scenes against real game projections in an offline browser."""
from contextlib import closing
import json
import unittest
from unittest.mock import patch

import club
import mafia
import test_p30_ui as ui
import test_tables46_ui as base
from test_business import C


def game(room):
    state = club.table(room)
    names = dict(zip("12345", ("Ира", "Олег", "Майя", "Павел", "Мирон")))
    state.update(ps=list(names), names=names, phase="game", rev=10)
    if room == "city":
        club.startcity(state)
        state["owners"][1] = state["owners"][3] = "1"
        state["build"][3] = 1
        state["pos"]["3"] = 6
    else:
        with patch.object(mafia, "deal", return_value=["maf", "doc", "com", "civ", "civ"]):
            mafia.start(state)
    return state


class ImmersiveTables(unittest.TestCase):
    setUpClass = classmethod(ui.Responsive.setUpClass.__func__)
    tearDownClass = classmethod(ui.Responsive.tearDownClass.__func__)
    setUp = base.LiveTables.setUp
    live = base.LiveTables.live
    open = ui.Responsive.open

    def board(self, state, viewer="1", width=320, motion="reduce"):
        # The generic smoke fixture leaves the club lots empty. Serve real lot data.
        html = ui.render_template("club").replace("lots=[]", "lots=" + json.dumps(club.LOTS))
        with patch.object(ui, "render_template", return_value=html):
            page, errors = self.open("club", width, motion)
        self.addCleanup(self.assertFalse, errors)
        calls = []

        def table(route):
            request = route.request.post_data_json
            op = request["op"]
            if op == "view" and request.get("rev") == state["rev"]:
                return route.fulfill(json={"same": True})
            if op != "view":
                self.assertEqual(request["rev"], state["rev"])
                self.assertIn(op, club.legal(state, viewer))
                calls.append(op)
                with patch.object(club.rng, "randint", side_effect=[2, 3]):
                    club.GO[state["k"]](state, viewer, op, request)
                state["rev"] += 1
            with closing(self.g.connect()) as db:
                route.fulfill(json=club.view(db, C, state, viewer))

        page.route("**/table", table)
        # Inspect the actual boundary into WebGL without a production debug hook.
        page.evaluate("""async () => {
          const {LiveTable} = await import('/visual34/tables46.js')
          const update = LiveTable.prototype.update
          LiveTable.prototype.update = function(data) {
            window.scene = this
            return update.call(this, data)
          }
          localStorage.setItem('28v7.quality','normal')
        }""")
        page.evaluate("k => openTable(k)", state["k"])
        page.locator("#play").wait_for(timeout=7000)
        self.live(page, auto=motion != "reduce")
        return page, calls

    def test_mafia_private_role_then_public_day_vote(self):
        state = game("mafia")
        state["_night"].update(heal="2", check="4")
        page, calls = self.board(state)
        self.assertEqual(page.evaluate("scene.slot.stage"), "night")
        self.assertEqual(page.evaluate("scene.slot.seats.map(s=>s.role)"), [None] * 5)
        self.assertFalse(page.evaluate("scene.motion.length"))
        page.locator(".role16").tap()
        self.assertEqual(page.evaluate("scene.slot.seats.map(s=>s.role)"), ["maf"] + [None] * 4)
        page.locator(".role16").tap()
        self.assertFalse(page.evaluate("[...scene.shelf.keys()].some(k=>k.includes('maf'))"))
        self.assertEqual(page.locator('[data-a^="!kill:"]').count(),0)
        self.assertNotIn("Кого убить",page.locator("#play").inner_text())
        page.locator(".role16").tap()
        page.locator('[data-a="!kill:5"]').tap()
        self.assertFalse(calls)
        page.locator('[data-a="sure:kill:5"]').tap()
        page.locator('.table46[data-revision="11"]').wait_for()
        self.assertEqual(page.evaluate("scene.slot.stage"), "day")
        self.assertEqual(page.evaluate("scene.slot.seats.map(s=>s.role)"), [None] * 4 + ["civ"])
        page.locator('[data-a="!lynch:2"]').tap()
        page.locator('.table46[data-revision="12"]').wait_for()
        self.assertEqual(page.evaluate("scene.current.votes"), [0, 1, 0, 0, 0])
        self.assertEqual(calls, ["kill:5", "lynch:2"])

    def test_spectator_receives_no_private_targets_or_roles(self):
        state = game("mafia")
        state["_night"].update(kill={"1": "4"})
        state["_checks"]["3"] = {"1": True}
        page, calls = self.board(state, viewer="9", width=390)
        page.locator(".role16").tap()
        self.assertFalse(page.evaluate("scene.slot.seats.some(s=>s.role||s.votes||s.me)"))
        self.assertFalse(page.evaluate("['picks','team','checks','role','lynch'].some(k=>k in scene.slot)"))
        self.assertFalse(page.locator(".target16").count())
        self.assertFalse(calls)

    def test_city_lots_roll_and_dispose(self):
        state = game("city")
        page, calls = self.board(state)
        self.assertEqual(page.locator(".board .lot").count(), len(club.LOTS))
        self.assertEqual(page.evaluate("scene.current.levels"), state["build"])
        page.locator('[data-a="lot:1"]').first.tap()
        page.locator('[data-a="!build:1"]').tap()
        page.locator('.table46[data-revision="11"]').wait_for()
        self.assertEqual(page.evaluate("scene.current.levels[1]"), 1)
        page.locator('[data-a="!roll"]').tap()
        page.locator('.table46[data-revision="12"]').wait_for()
        self.assertEqual(page.evaluate("scene.current.dice"), [2, 3])
        self.assertEqual(page.evaluate("scene.current.cars.get('1')"), 5)
        self.assertEqual(page.evaluate("scene.current.focus"), 5)
        self.assertEqual(calls, ["build:1", "roll"])
        page.locator("#mode46").tap()
        self.assertTrue(page.evaluate("scene.closed && !scene.transient.length && !scene.shelf.size"))
        self.assertFalse(page.locator(".board canvas.table46").count())
        self.assertTrue(page.locator('[data-a="!buy"]').is_enabled())

    def test_city_animated_move_stops_at_reduced_motion(self):
        page, calls = self.board(game("city"), motion="no-preference", width=390)
        page.evaluate("""()=>{
          const original = scene.layout.bind(scene)
          scene.layout = () => {
            original()
            if(scene.current.rev===11 && scene.motion.length) window.animated=true
          }
        }""")
        page.locator('[data-a="!roll"]').tap()
        page.locator('.table46[data-revision="11"]').wait_for()
        self.assertTrue(page.evaluate("window.animated"))
        page.emulate_media(reduced_motion="reduce")
        page.wait_for_function("!scene.motion.length")
        self.assertFalse(page.evaluate("scene.closed"))
        self.assertEqual(page.evaluate("scene.current.cars.get('1')"), 5)
        self.assertEqual(calls, ["roll"])

    def test_mafia_context_loss_keeps_state_and_can_retry(self):
        page, calls = self.board(game("mafia"))
        page.eval_on_selector("canvas.table46", """canvas => {
            canvas.dispatchEvent(new Event('webglcontextlost', {cancelable:true}))
        }""")
        page.locator(".error46").wait_for()
        self.assertTrue(page.evaluate("scene.closed && !scene.transient.length"))
        self.assertEqual(page.locator('[data-a^="!kill:"]').count(),0)
        page.locator(".role16").tap()
        self.assertTrue(page.locator('[data-a="!kill:2"]').is_enabled())
        page.locator(".role16").tap()
        self.live(page)
        self.assertFalse(page.evaluate("scene.slot.seats.some(s=>s.role)"))
        self.assertFalse(calls)
