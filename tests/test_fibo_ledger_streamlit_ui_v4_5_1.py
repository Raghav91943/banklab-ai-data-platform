"""Regression tests for the Streamlit FIBO ledger inspect button.

Widget keys must not overlap result/session-state keys assigned by the app.
These checks parse app_poc.py; no Streamlit runtime or live Fluree required.
"""
import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app_poc.py"


def _find_inspect_button():
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "button" or not node.args:
            continue
        if isinstance(node.args[0], ast.Constant) and node.args[0].value == "Inspect live FIBO ledger":
            return node
    raise AssertionError("FIBO inspect button not found")


def _button_key(node):
    values = [x.value for x in node.keywords if x.arg == "key"]
    assert len(values) == 1
    assert isinstance(values[0], ast.Constant)
    return values[0].value


def test_fibo_button_key_is_not_result_storage_key():
    button = _find_inspect_button()
    assert _button_key(button) == "fibo_ledger_inspect_button"
    assert _button_key(button) != "fibo_ledger_status"


def test_fibo_status_remains_session_result_not_widget_state():
    source = APP.read_text(encoding="utf-8")
    assert "st.session_state['fibo_ledger_status']=fibo_ledger.status()" in source
    assert "summary=st.session_state.get('fibo_ledger_status')" in source
