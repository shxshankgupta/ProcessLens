"""AppTest UI tests covering live recording, 0-sample 'Collecting data...', Pause/Resume/Stop, and refresh."""

from __future__ import annotations

import os
import time

from streamlit.testing.v1 import AppTest


def _run_app_with_test_session() -> None:
    import os

    import psutil
    import streamlit as st

    import app as app_mod
    from processlens.models import SessionConfig

    col = app_mod.get_collector()
    if st.session_state.get("_test_start") and col.get_status_snapshot().active_session is None:
        me = psutil.Process(os.getpid())
        col.start_session(
            SessionConfig(
                target_pid=me.pid,
                target_create_time=me.create_time(),
                process_name="TestProcess",
                include_children=False,
                interval_sec=0.5,
            )
        )
        st.session_state["_test_start"] = False

    app_mod.main()


def _content_buttons(at: AppTest):
    return [b for b in at.button if not (b.key or "").startswith("nav_btn_")]


def _click_nav(at: AppTest, title: str) -> None:
    target = next(b for b in at.button if b.label.startswith(f"**{title}**"))
    target.click().run()


def test_live_recording_empty_state_pause_resume_refresh_and_stop(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "live_ui.db"
    monkeypatch.setenv("PROCESSLENS_DB_PATH", str(db_path))

    import app as app_mod

    monkeypatch.setattr(app_mod, "DEFAULT_DB_PATH", db_path)

    at1 = AppTest.from_function(_run_app_with_test_session, default_timeout=20)
    at1.session_state["_test_start"] = True
    at1.run()
    assert not at1.exception

    try:
        # 0. Shared 4-card nav strip renders with Monitor active and clean wordmark
        nav_labels = [b.label for b in at1.button if (b.key or "").startswith("nav_btn_")]
        assert len(nav_labels) == 4
        assert "ProcessLens" in " ".join(m.value for m in at1.markdown)

        # 1. Immediately at 0 samples: all 3 chart cards show "Collecting data...", Pause & Stop aligned
        md_0 = " ".join(m.value for m in at1.markdown)
        assert md_0.count("Collecting data...") == 3
        assert "pl-metric-strip" in md_0
        assert [b.label for b in _content_buttons(at1)] == ["Pause", "Stop"]

        # 2. After collector records samples: CPU, Memory, and Top 5 Helpers charts all render
        time.sleep(1.3)
        at1.run()
        assert not at1.exception
        charts_1 = at1.get("plotly_chart")
        assert len(charts_1) == 3

        # 3. Pause -> Resume & Stop shown
        pause_btn = next(b for b in _content_buttons(at1) if b.label == "Pause")
        pause_btn.click().run()
        assert not at1.exception
        assert [b.label for b in _content_buttons(at1)] == ["Resume", "Stop"]

        # 4. Simulated browser refresh (new AppTest instance reading same cached collector/DB)
        at2 = AppTest.from_function(_run_app_with_test_session, default_timeout=20)
        at2.run()
        assert not at2.exception
        assert [b.label for b in _content_buttons(at2)] == ["Resume", "Stop"]
        assert len(at2.get("plotly_chart")) == 3

        # 5. Stop -> returns to Home table; selecting a row enables Record cleanly in dark & light modes
        stop_btn = next(b for b in _content_buttons(at2) if b.label == "Stop")
        stop_btn.click().run()
        assert not at2.exception
        assert [b.label for b in _content_buttons(at2)] == ["Refresh", "Record"]
        record_btn = next(b for b in _content_buttons(at2) if b.label == "Record")
        assert record_btn.disabled is True
        first_row_chk = next(c for c in at2.checkbox if (c.key or "").startswith("home_app_chk_"))
        first_row_chk.set_value(True).run()
        assert not at2.exception
        record_btn = next(b for b in _content_buttons(at2) if b.label == "Record")
        assert record_btn.disabled is False

        # 6. Exercise Advanced: adjust thresholds and load [DEMO] runs
        _click_nav(at2, "Advanced")
        assert not at2.exception
        min_dur_input = next(n for n in at2.number_input if n.key == "growth_min_minutes")
        min_dur_input.set_value(10.0).run()
        assert float(at2.session_state["growth_min_minutes"]) == 10.0

        load_demo_btn = next(b for b in _content_buttons(at2) if "Load [DEMO]" in b.label)
        load_demo_btn.click().run()
        assert not at2.exception

        # 7. Exercise Compare: paired selectors, comparability warnings, charts, right-aligned table
        _click_nav(at2, "Compare")
        assert not at2.exception
        assert len(at2.selectbox) == 2
        assert len(at2.get("plotly_chart")) == 2
        cmp_md = " ".join(m.value for m in at2.markdown)
        assert "pl-data-table" in cmp_md
        assert '<th class="num">Difference (%)</th>' in cmp_md

        # 8. Exercise Saved Runs: picker + export + delete a demo run cleanly
        _click_nav(at2, "Saved Runs")
        assert not at2.exception
        assert len(at2.selectbox) == 1
        assert len(at2.get("plotly_chart")) == 3

        # 9. Toggle Light theme -> renders exact ui_changes palette and keeps controls working
        toggle = next(t for t in at2.toggle if t.key == "light_theme_toggle")
        toggle.set_value(True).run()
        assert not at2.exception
        saved_light_md = " ".join(m.value for m in at2.markdown)
        assert "#f6ebdd" in saved_light_md
        assert "#fffaf1" in saved_light_md
        assert "#30271f" in saved_light_md

        del_btn = next(b for b in _content_buttons(at2) if b.label == "Delete Run")
        del_btn.click().run()
        assert not at2.exception
    finally:
        # Clean up cached collector thread created inside AppTest context
        try:
            app_mod.get_collector().shutdown()
            app_mod.get_database().close()
            app_mod.get_collector.clear()
            app_mod.get_database.clear()
        except Exception:
            pass
