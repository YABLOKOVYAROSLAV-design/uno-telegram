"""Pure template assembly smoke tests, no server startup or database."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).parent

class Templates(unittest.TestCase):
    def test_assets_and_injection(self):
        source = (ROOT / 'server.py').read_text()
        ast_tree = ast.parse(source)
        helper = next(n for n in ast_tree.body if isinstance(n, ast.FunctionDef) and n.name == 'game_page')
        env = {'Path': Path, '__file__': str(ROOT / 'server.py'),
               'DEPTH': (ROOT / 'depth.html').read_bytes(),
               'P30_CSS': (ROOT / 'design-system.css').read_bytes(),
               'P30_UI': (ROOT / 'ui.js').read_bytes(),
               'P31_RENDERER': (ROOT / 'uno-renderer.js').read_bytes()}
        exec(compile(ast.Module(body=[helper], type_ignores=[]), '<render>', 'exec'), env)
        for name in ('index','club','sport','stocks','business','markets','admin'):
            with self.subTest(page=name):
                html = env['game_page'](name+'.html', depth=name!='admin')
                self.assertEqual(html.count(b'id="p30-design-system"'), 1)
                self.assertEqual(html.count(b'id="p30-ui"'), 1)
                self.assertEqual(html.count(b'id="p31-uno-renderer"'), int(name=='index'))
                self.assertIn(('data-p30-page="'+name+'"').encode(), html)
                self.assertIn(b'viewport-fit=cover', html)
                self.assertEqual(b'id="club-depth"' in html, name!='admin')
        docker = (ROOT / 'Dockerfile').read_text()
        self.assertIn('COPY design-system.css ui.js uno-renderer.js ./', docker)
        self.assertIn('PANEL=game_page("admin.html", depth=False)', source)

if __name__ == '__main__':
    unittest.main()
