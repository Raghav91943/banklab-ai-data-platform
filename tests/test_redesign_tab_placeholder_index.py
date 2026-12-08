"""Regression: the sixth page now renders the real Stage 5A/B agent UI.

Older versions of this test checked an array of four planned-tab placeholders.
That assumption is obsolete now that Stage 3, Stage 4 and Stage 5A/B exist.
"""
import ast
from pathlib import Path


def test_six_tabs_have_current_stage5_wiring():
    app = Path(__file__).resolve().parents[1] / 'app_redesign.py'
    source = app.read_text()
    tree = ast.parse(source)
    names = [node.value for node in ast.walk(tree)
             if isinstance(node, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == 'names' for t in node.targets)]
    assert len(names) == 1
    assert isinstance(names[0], ast.List) and len(names[0].elts) == 6
    assert 'with tabs[4]:' in source
    assert 'with tabs[5]:' in source
    assert 'from banklab_poc.redesign_stage5_tab import render as render_stage5' in source
    assert 'for i, name in enumerate(names[4:], start=4):' not in source
