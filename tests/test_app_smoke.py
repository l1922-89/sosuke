"""Run the whole app headless and make sure no page raises."""
import pytest

pytest.importorskip("streamlit.testing.v1")


def test_app_runs_without_errors():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file("../app.py", default_timeout=120).run()
    assert not at.exception, [e.message for e in at.exception]
    labels = [t.label for t in at.tabs]
    assert labels[0] == "Job feed" and "Profile" in labels
