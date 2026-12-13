"""Every function that imports a shared-layer module must have the layer
(SetUserData didn't, and saving a profile name failed on staging, 2026-12-11)."""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), '..', '..', '..')
LAYER = os.path.join(ROOT, 'src', 'layer', 'python')


def test_functions_importing_layer_modules_have_the_layer():
    template = open(os.path.join(ROOT, 'template.yaml'), encoding='utf-8').read()
    layer_modules = {f[:-3] for f in os.listdir(LAYER) if f.endswith('.py')}
    blocks = re.split(r'\n  (?=[A-Za-z0-9]+:\n    Type:)', template)
    missing = []
    for block in blocks:
        code = re.search(r'CodeUri: (src/[\w/]+)', block)
        if "'AWS::Serverless::Function'" not in block or not code:
            continue
        app = os.path.join(ROOT, code.group(1), 'app.py')
        if not os.path.exists(app):
            continue
        imports = set(re.findall(r'^(?:import|from) (\w+)', open(app, encoding='utf-8').read(), re.M))
        if imports & layer_modules and 'Layers:' not in block:
            missing.append(code.group(1))
    assert missing == []
