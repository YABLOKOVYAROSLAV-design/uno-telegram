"""Offline responsive smoke checks using actual served templates and synthetic data.

No Telegram token, live quotes, or production database is used.
Run: python -m unittest -v test_p30_ui (requires Playwright + Chromium).
"""
import ast
import json
import os
from pathlib import Path
import shutil
import unittest
import time
from unittest.mock import patch

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).parent
PAGES = ("index", "club", "sport", "stocks", "business", "markets", "admin")
WIDTHS = (320, 360, 390, 430)
NOW = 1797732000
STUB = """window.Telegram = {WebApp: {
 initData: 'synthetic-only', initDataUnsafe: {start_param: 'fixture', user:{id:1}},
 ready(){}, expand(){}, setHeaderColor(){}, setBackgroundColor(){}, onEvent(){},
 BackButton:{show(){},hide(){},onClick(){}}, HapticFeedback:{notificationOccurred(){},impactOccurred(){}}
}};"""
COMMON = {"rev": 1, "me": "1", "safe": 123456789, "equip": {}}
FIXTURES = {
    "index": dict(COMMON, phase="lobby", players=["1", "2"], names={"1":"Игрок с длинным именем", "2":"Друг"},
        places=[], counts={"1":0,"2":0}, hand=[], titles={"1":"Господин","2":"Господин"}, scores=[], avatars={},
        events=[], date="2026-12-20", serverNow=NOW, evening={"n":0}, online=["1","2"], deckSize=0, levels={}, completed=0),
    "club": dict(COMMON, tables={}, admin=True, skins=[]),
    "sport": dict(balance=123456789, weekly=100000, held=0, profit=0, w=NOW, base=100000,
        status="Тестовая линия", line=[], finished=[], markets={}, leagues={}, t=NOW),
    "stocks": dict(COMMON, now=NOW, rub=12345678900, usd=0, rub_hold=0, usd_hold=0,
        positions={}, deposited=10000000, capital=dict(wallet=123456789,savings=0,invest=100000,ingame=0,lent=0,debt=0),
        popular={}, ranking=[], snaps=[], catalog={}, orders=[], ops=[], fee_bp=15, fx_bp=50),
    "business": dict(wallet=123456789, assets=123456789, offers=[], mine=[], catalog=[], club=[], listings=[], loans=[],
        rules=dict(resale=80,kassa_days=3,manager=10,min_odds=2,freebet=50,loan_max=100000,loan_share=50,loan_rate=400,pool_hours=72)),
    "markets": dict(safe=123456789, held=0, own=[], pinned=[], top=[], cats={}, mine=[], hours=[24,48]),
    "admin": dict(players=[dict(id="1",n="Игрок с длинным именем для проверки таблицы",level="Господин",safe=123456789,seen=NOW,ingame=0,vault=0,debt=0,freebet=100000)],
        economy=dict(wallets=123456789,ingame=0),tables=[]),
}
EXPECTED = {"index":"#lobbyPack", "club":".home17 .tile", "sport":"#nav button", "stocks":".hero h1",
            "business":".hero h1", "markets":"#tabs button", "admin":"button.card"}
ACTIONS = {"index":"#menuBtn", "club":".home17 .tile", "sport":"#nav button", "stocks":"nav.tabs button",
            "business":".lens22 button", "markets":"#tabs button", "admin":"#nav button"}


def render_template(name):
    # Execute only the actual pure rendering helper, not the bot/poller.
    tree = ast.parse((ROOT / "server.py").read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "game_page")
    env = {"Path": Path, "__file__": str(ROOT / "server.py"),
           "DEPTH": (ROOT / "depth.html").read_bytes(),
           "P30_CSS": (ROOT / "design-system.css").read_bytes(),
           "P30_UI": (ROOT / "ui.js").read_bytes(),
           "P31_RENDERER": (ROOT / "uno-renderer.js").read_bytes()}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "<render>", "exec"), env)
    return env["game_page"](name + ".html", depth=name != "admin").decode().replace("__LOTS__", "[]")


class Responsive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        path = os.environ.get("CHROMIUM_PATH") or shutil.which("chromium")
        cls.browser = cls.pw.chromium.launch(**({"executable_path": path} if path else {}))

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, name, width, reduced="no-preference"):
        page = self.browser.new_page(viewport={"width": width, "height": 780},
            is_mobile=True, has_touch=True, reduced_motion=reduced)
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        def route(r):
            url = r.request.url
            if url.startswith("https://p30.test/visual34/"):
                asset = ROOT / "visual34" / url.rsplit("/", 1)[-1]
                r.fulfill(path=asset)
            elif "telegram.org/js/" in url:
                r.fulfill(content_type="application/javascript", body=STUB)
            elif r.request.method == "POST":
                r.fulfill(json=FIXTURES[name])
            elif url.startswith("https://p30.test/"):
                r.fulfill(content_type="text/html; charset=utf-8", body=render_template(name))
            else:
                r.abort()

        page.route("**/*", route)
        page.route_web_socket("**/*", lambda ws: None)  # intercept offline, no synchronous close during navigation
        page.goto("https://p30.test/" + name)
        page.locator(EXPECTED[name]).first.wait_for(timeout=8000)
        page.evaluate("document.fonts.ready")
        return page, errors

    def test_mobile_widths_and_touch(self):
        for name in PAGES:
            for width in WIDTHS:
                with self.subTest(page=name, width=width):
                    page, errors = self.open(name, width)
                    try:
                        self.assertEqual(page.locator("html").get_attribute("data-p30-page"), name)
                        overflow = page.evaluate("""() => ({width: document.documentElement.scrollWidth, offenders: [...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > innerWidth + 1 && e.getBoundingClientRect().width > 0).slice(0, 12).map(e => e.tagName + '.' + String(e.className))})""")
                        self.assertLessEqual(overflow["width"], width + 1, str(overflow["offenders"]))
                        actions = page.locator(ACTIONS[name])
                        for control in actions.all():
                            if control.is_visible():
                                box = control.bounding_box()
                                self.assertGreaterEqual(box["height"], 43.9)
                                self.assertGreaterEqual(box["width"], 43.9)
                        self.assertFalse(errors)
                    finally:
                        page.close()

    def test_shared_design_reduced_motion_and_safe_area(self):
        for name in PAGES:
            with self.subTest(page=name):
                page, errors = self.open(name, 390, "reduce")
                self.assertEqual(page.locator("#p30-design-system").count(), 1)
                self.assertEqual(page.locator("#p30-ui").count(), 1)
                self.assertEqual(page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--p30-bg').trim()"), "#0c101b")
                self.assertLessEqual(page.evaluate("parseFloat(getComputedStyle(document.querySelector('button')).transitionDuration)"), 0.0001)
                page.evaluate("document.documentElement.style.setProperty('--tg-content-safe-area-inset-top','32px')")
                self.assertEqual(page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--tg-content-safe-area-inset-top').trim()"), "32px")
                self.assertFalse(errors)

    def test_p32_quote_source_and_stale_status(self):
        now = int(time.time())
        fixture = dict(now=now, catalog={
            "STALE": ["Старая котировка", "ru", "RUB", 1, 100000000, 98000000, now-3600, 0, 1000, "share",
                      "Мосбиржа ISS", now-600, False],
            "FRESH": ["Новая котировка", "crypto", "USD", 1, 100000000, 98000000, now-5, 0, 1000, "crypto",
                      "Kraken", now-2, True],
        }, bars=[], history=[], fx=["100", "20.12.2026"], rub_hold=100050,
            orders=[dict(id=1, code="STALE", side="buy", kind="limit", q=10, target=100000000,
                         cur="RUB", status="open", hold=100050, t=now-20, fill_t=None, note=None)])
        with patch.dict(FIXTURES["stocks"], fixture):
            page, errors = self.open("stocks", 320)
            page.get_by_role("button", name="В резерве", exact=False).click()
            self.assertIn("Резерв", page.locator(".ord").inner_text())
            self.assertIn("Активные", page.locator("#main").inner_text())
            page.evaluate("go('market')")
            page.get_by_role("button", name="Старая котировка", exact=False).first.click()
            self.assertIn("Мосбиржа ISS", page.locator("#dQuote").inner_text())
            self.assertIn("Нет свежих данных", page.locator("#dQuote").inner_text())
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 321)
            page.locator(".watch34").click()
            self.assertEqual(page.locator(".watch34").get_attribute("aria-pressed"), "true")
            page.evaluate("closeSheet()")
            page.get_by_role("button", name="Новая котировка", exact=False).first.click()
            self.assertIn("Kraken", page.locator("#dQuote").inner_text())
            self.assertIn("Свежая котировка", page.locator("#dQuote").inner_text())
            self.assertFalse(errors)

            page.evaluate("closeSheet()")
            page.get_by_role("button", name="★ Избранное").click()
            self.assertEqual(page.locator("#list .it").count(), 1)
            self.assertIn("Старая котировка", page.locator("#list").inner_text())
            self.assertFalse(errors)

    def test_active_table_priority(self):
        tables = {"poker": dict(n=3, phase="game", mine=False), "city": dict(n=2, phase="lobby", mine=True)}
        with patch.dict(FIXTURES["club"], tables=tables):
            page, errors = self.open("club", 320)
            self.assertEqual(page.locator(".spotlight34").get_attribute("data-a"), "go:city")
            self.assertIn("Вернуться", page.locator(".spotlight34").inner_text())
            self.assertEqual(page.locator(".live34 button").count(), 2)
            self.assertFalse(errors)

    def test_p32_calendar_capital_and_ownership(self):
        page, errors = self.open("club", 320)
        page.evaluate("""() => document.querySelector('#root').insertAdjacentHTML('beforeend',
          calendar32({repayment:[{kind:'bank',direction:'out',due:1797800000,bill:1797900000,amount:1100,now:1050}],peers:{people:[]}})
          +capital32({capital:9000,capital_parts:{wallet:10000,bank_debt:-1000}}))""")
        self.assertIn("Кредит банка", page.locator(".calendar32").inner_text())
        page.locator(".capital32 summary").click()
        self.assertIn("Основной долг банка", page.locator(".capital32").inner_text())
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 321)
        self.assertFalse(errors)
        page, errors = self.open("business", 320)
        page.evaluate("""() => document.querySelector('#main').insertAdjacentHTML('beforeend',
          ownership32({owners:[{name:'Алиса',pct:75},{name:'Боб',pct:25}],mine:75})
          +businessChart32({week_in:4000,week_cost:5000,chart:[['2026-12-19',1000],['2026-12-20',-2000]]}))""")
        self.assertEqual(page.locator(".share32 i").count(), 2)
        self.assertEqual(page.locator(".negative32").count(), 1)
        self.assertIn("Расходы", page.locator(".performance32").inner_text())
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 321)
        self.assertFalse(errors)

    def test_p32_incomplete_valuation(self):
        with patch.dict(FIXTURES["stocks"], dict(valuation=dict(complete=False,missing=["TEST"],fx_missing=True,fx_stale=True))):
            page, errors = self.open("stocks", 320)
            self.assertIn("Оценка неполная", page.locator(".valuation32").inner_text())
            self.assertIn("Доходность временно недоступна", page.locator("#main").inner_text())
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 321)
            self.assertFalse(errors)

    def test_new_wallet_and_net_ticket(self):
        with patch.dict(FIXTURES['club'],economy=dict(season=1,run=7),safe=220000):
            page,errors=self.open("club",320,"reduce")
            self.assertIn("8 000",page.locator('.hero37').inner_text())
            self.assertEqual(page.locator('.short37 button').count(),4)
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"),321)
            self.assertFalse(errors)
            page.close()
        now=1797865200
        match=dict(id=7,t=now+1800,s='NotStarted',h='A',a='B',l=39,seen=now,
                   o={8250:1.75,8253:4,8256:3},score=[None,None],sec=0)
        with patch.dict(FIXTURES['sport'],walletOnly=True,weekly=0,base=0,balance=202000,t=now,
                        held=0,profit=0,line=[match],leagues={39:'АПЛ'},lineSeen=now,
                        markets={8250:['1X2','П1'],8253:['1X2','П2'],8256:['1X2','Х']}):
            page,errors=self.open('sport',320,'reduce')
            page.set_default_timeout(4000)
            page.locator('[data-a="pick:7:8250"]').click()
            page.locator('#ticket button').click()
            page.locator('#amount').fill('1000')
            receipt=' '.join(page.locator('.receipt37').inner_text().split())
            for value in ('201 000','15 ₽','1 735'):
                self.assertIn(value,receipt)
            self.assertNotIn('Фрибет',page.locator('body').inner_text())
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"),321)
            self.assertFalse(errors)

    def test_p33_coupon_and_provider_information(self):
        fixture = dict(source="SStats",t=1797800000,lineSeen=1797799900,retryAt=1797800100)
        with patch.dict(FIXTURES["sport"], fixture):
            page, errors = self.open("sport", 320)
            page.locator(".source33").wait_for()
            self.assertIn("Пауза API", page.locator(".source33").inner_text())
            page.evaluate("""() => {
              const el=document.createElement('section');el.id='coupon-fixture';
              el.innerHTML=progress33({legs:[{r:1},{r:0},{}]})+
              result33({resolution:'cancelled'})+result33({resultDeadline:1797900000});
              document.body.append(el);
            }""")
            self.assertIn("2 из 3", page.locator("#coupon-fixture .progress33").inner_text())
            self.assertIn("Матч отменён", page.locator("#coupon-fixture .reason33").first.inner_text())
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 321)
            self.assertFalse(errors)

    def test_business_budget_and_equity_history(self):
        catalog = [dict(kind="coffee", name="Кофейня", price=10000, about="Тест"),
                   dict(kind="office", name="Офис", price=60000, about="Тест")]
        with patch.dict(FIXTURES["business"], wallet=15000, catalog=catalog):
            page, errors = self.open("business", 320)
            page.get_by_role("button", name="По бюджету").click()
            self.assertEqual(page.locator("#catalog35 .card").count(), 1)
            self.assertIn("Кофейня", page.locator("#catalog35").inner_text())
            page.get_by_role("button", name="Свернуть или раскрыть карту").click()
            self.assertFalse(page.locator("#town22").is_visible())
            self.assertFalse(errors)
            page.close()
        with patch.dict(FIXTURES["stocks"], snaps=[["2026-12-01",10000],["2026-12-02",12500]]):
            page, errors = self.open("stocks", 320)
            page.locator(".equity35 input").press("Home")
            self.assertIn("2026-12-01", page.locator(".equity35 output").inner_text())
            page.evaluate("render()")
            self.assertIn("2026-12-01", page.locator(".equity35 output").inner_text())
            self.assertFalse(errors)
            page.close()

    def test_coupon_long_status_and_refund_deadline(self):
        hint = "Матч завершён · уточняем счёт за 90 минут"
        leg = dict(id=83, league="Франция", title="Castaneenne — Marseille", label="П2",
                   price=1.06, hint=hint, resultDeadline=NOW+7200)
        legs = [dict(leg, id=81, title="Лион — Лилль", r=1, result=[0,2], resolution="confirmed90"),
                dict(leg, id=82, title="Монако — Пари Сен-Жермен", current=[1,1], resultDeadline=None),
                leg]
        slip = dict(id=11, t=NOW, u=1, k=3, stake=1000, possible=1191, legs=legs)
        data = dict(u=1, rows=[], mine=[slip], friends=[slip], archive=[slip])
        with patch.dict(FIXTURES["sport"], data):
            for width in WIDTHS:
                with self.subTest(width=width):
                    page, errors = self.open("sport", width, "reduce")
                    page.locator('[data-a="tab:2"]').click()
                    last = page.locator('[data-a="detail:83"]')
                    last.wait_for(timeout=4000)
                    self.assertIn(hint, last.inner_text())
                    self.assertIn("возврат по исходу", last.locator(".reason33").inner_text())
                    for item in page.locator("article[data-slip] .leg10").all():
                        metrics = item.evaluate("""el => {
                            const [score, title, pick, status, note] = Array.from(el.children,
                                node => node.getBoundingClientRect());
                            return { width: el.clientWidth, title: title.width, status: status.width,
                                overflow: el.scrollWidth-el.clientWidth, height:el.clientHeight,
                                stacked: pick.top >= title.bottom-1 && status.top >= pick.bottom-1 &&
                                    (!note || (note.top >= status.bottom-1 && note.width >= el.clientWidth*.8)) };
                        }""")
                        self.assertGreater(metrics["title"], metrics["width"]*.65, metrics)
                        self.assertGreater(metrics["status"], metrics["width"]*.8, metrics)
                        self.assertTrue(metrics["stacked"], metrics)
                        self.assertLessEqual(metrics["overflow"], 1, metrics)
                        self.assertLess(metrics["height"], 250, metrics)
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width+1)
                    self.assertFalse(errors)
                    page.close()

    def test_home_game_cards_no_numbers_or_art_overlap(self):
        expected = ["Уно", "Дурак", "Покер", "21 очко", "Нарды", "Кварталы", "Мафия"]
        for width in WIDTHS:
            with self.subTest(width=width):
                page, errors = self.open("club", width, "reduce")
                tiles = page.locator(".home17 .tile")
                self.assertEqual(tiles.locator(".tile-label17>b").all_text_contents(), expected)
                self.assertEqual(tiles.locator(".cap").count(), 0)
                for tile in tiles.all():
                    label = tile.locator(".tile-label17")
                    art = tile.locator(".tile-visual17")
                    self.assertEqual(art.get_attribute("aria-hidden"), "true")
                    self.assertEqual(art.locator(".art34").count(), 1)
                    bounds = tile.evaluate("""el => {
                      const label=el.querySelector('.tile-label17'), art=el.querySelector('.tile-visual17');
                      const lb=label.getBoundingClientRect(), ab=art.getBoundingClientRect(), tb=el.getBoundingClientRect();
                      const fits=[...label.children].every(c => {
                        const range=document.createRange(); range.selectNodeContents(c);
                        return [...range.getClientRects()].every(r=>r.left>=tb.left-1&&r.right<=tb.right+1&&r.top>=tb.top-1&&r.bottom<=tb.bottom+1);
                      });
                      return {nonoverlap: lb.right<=ab.left+1 || ab.bottom<=lb.top+1, fits, artWidth:ab.width, clip:getComputedStyle(art).overflow};
                    }""")
                    self.assertTrue(bounds["nonoverlap"], bounds)
                    self.assertTrue(bounds["fits"], bounds)
                    self.assertGreaterEqual(bounds["artWidth"], 39)
                    self.assertEqual(bounds["clip"], "hidden")
                self.assertFalse(errors)
                page.close()

    def test_lobby_covers_and_long_city_name(self):
        for width in (320, 390):
            page, errors = self.open("club", width, "reduce")
            for key in ("durak", "poker", "21", "nard", "city", "mafia"):
                with self.subTest(width=width, key=key):
                    bounds = page.evaluate("""async key=>{
                        room=key
                        s={...s,phase:'lobby',ps:['1','2'],ready:['2'],names:{1:'Игрок',2:'Алиса'},
                           ops:{ready:'Я готов',leave:'Выйти',config10:1},edition:{name:'Владивосток',rule:'Игра',desc:'Правила'},
                           atlas:{},stake:key==='poker'?1000:0,balance:123456,log:[]}
                        render(null)
                        await document.fonts.ready
                        const hero=document.querySelector('.hero17'),art=hero.querySelector('.art34')
                        const range=document.createRange()
                        range.selectNodeContents(hero.querySelector('h1'))
                        return [document.documentElement.scrollWidth,range.getBoundingClientRect().right,
                                art.getBoundingClientRect().left,art.classList.contains('a34-'+key)]
                    }""",key)
                    self.assertLessEqual(bounds[0], width+1)
                    self.assertLessEqual(bounds[1], bounds[2]+1)
                    self.assertTrue(bounds[3])
                    self.assertFalse(errors)
            page.close()

    def test_existing_home_filter_and_markets_dialog(self):
        page, errors = self.open("club", 320)
        page.locator('[data-filter20="cards"]').click()
        self.assertEqual(page.locator('.home17 .tile:visible').count(), 4)
        page.locator('[data-filter20="all"]').click()
        self.assertEqual(page.locator('.home17 .tile:visible').count(), 7)
        self.assertFalse(errors)
        page, errors = self.open("markets", 320)
        page.locator('[data-a="tab:1"]').click()
        page.locator('[data-a="new"]').click()
        self.assertTrue(page.locator('dialog').evaluate("(el) => el.open"))
        self.assertFalse(errors)


if __name__ == "__main__":
    unittest.main()

