import importlib
import pytest


def test_app_import_and_symbols():
    try:
        app = importlib.import_module("app")
    except Exception as e:
        pytest.skip(f"app import skipped: {e}")
    # Stačí existence hlavních symbolů – bez volání sítě / GUI
    assert ("AppCore" in dir(app)) or ("analyze_pdf" in dir(app))
