"""Verify the public demo does not accept a check-in or render catalog bodies."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import logging
from pathlib import Path
import unittest
from unittest.mock import patch

import streamlit as st
from streamlit.testing.v1 import AppTest

from mind_reset.content.perspectives.base import PerspectiveRequest
from mind_reset.content.perspectives.catalog import PerspectiveCatalog
from mind_reset.content.perspectives.registry import get_perspective
from mind_reset.content.secular.catalog import CatalogEntry, ReviewStatus
from public_demo import NOTICE, UNAVAILABLE, demo_topics, reject
import public_demo_build


APP = Path(__file__).resolve().parents[1] / "public_demo.py"


class ReadOnlyDemoTests(unittest.TestCase):
    def setUp(self):
        st.cache_resource.clear()

    def test_platform_simulation_displays_all_topics_without_input(self):
        original = st.get_option
        overrides = {"server.enableXsrfProtection": False, "browser.gatherUsageStats": True}

        def option(key):
            return overrides[key] if key in overrides else original(key)

        with patch.object(st, "get_option", side_effect=option):
            app = AppTest.from_file(str(APP)).run()
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        for kind in (
            "text_input", "text_area", "file_uploader", "button", "form", "selectbox",
            "multiselect", "slider", "radio", "download_button", "chat_input",
        ):
            self.assertFalse(app.get(kind), kind)
        self.assertTrue(all(notices in [node.value for node in app.caption] for notices in NOTICE))
        topics = demo_topics()
        self.assertEqual(len(topics), 12)
        self.assertEqual(sum(map(len, topics.values())), 48)
        self.assertTrue(all(not released for group in topics.values() for _, released in group))
        self.assertNotIn("four_snapshot", app.session_state)

    def test_draft_and_unproven_published_content_are_rejected(self):
        adapter = get_perspective("christianity")
        topic = adapter.topics[0]
        for status, scope in ((ReviewStatus.DRAFT, "internal"), (ReviewStatus.PUBLISHED, "public_reflection")):
            with self.subTest(status=status):
                marker = "SYNTHETIC_BODY_SHOULD_NOT_RENDER"
                entry = CatalogEntry("fixture", 1, "zh", "christianity", topic, marker,
                                     "reflection_practice", "test.source", status, scope, "fixture")
                candidate = type(adapter)(PerspectiveCatalog({(topic, "zh"): entry}))

                def get(view):
                    return candidate if view == "christianity" else get_perspective(view)

                with patch("mind_reset.content.perspectives.registry.get_perspective", side_effect=get) as lookup:
                    app = AppTest.from_file(str(APP)).run()
                    lookup.assert_any_call("christianity")
                self.assertEqual(candidate.generate(PerspectiveRequest("zh", ("Calm",), (), 1, 3, "basic", topic)).status, "unavailable")
                self.assertNotIn(marker, repr(app))
                self.assertFalse(app.exception)

    def test_error_response_does_not_display_or_log_internal_detail(self):
        output = StringIO()
        marker = "SYNTHETIC_INTERNAL_ERROR_DETAIL"
        with (
            patch("mind_reset.content.perspectives.registry.get_perspective", side_effect=RuntimeError(marker)),
            redirect_stdout(output),
            redirect_stderr(output),
            self.assertLogs("mindharmony.public_demo", level="WARNING") as records,
        ):
            app = AppTest.from_file(str(APP)).run()
        self.assertFalse(app.exception)
        self.assertEqual([error.value for error in app.error], [UNAVAILABLE])
        self.assertFalse(app.get("tab"))
        self.assertNotIn(marker, output.getvalue())
        self.assertEqual([item.getMessage() for item in records.records], ["DEMO_CONTENT_INIT_FAILED"])
        self.assertTrue(all(item.exc_info is None for item in records.records))

    def test_unsafe_cors_or_error_detail_refuses_render(self):
        original = st.get_option
        for bad_key, bad_value, code in (
            ("server.enableCORS", False, "DEMO_CONFIG_CORS_REJECTED"),
            ("client.showErrorDetails", "full", "DEMO_CONFIG_ERROR_DETAILS_REJECTED"),
            ("client.showErrorDetails", "false", "DEMO_CONFIG_ERROR_DETAILS_REJECTED"),
            ("client.showErrorDetails", False, "DEMO_CONFIG_ERROR_DETAILS_REJECTED"),
        ):
            st.cache_resource.clear()
            with self.subTest(option=bad_key):
                def option(key):
                    return bad_value if key == bad_key else original(key)

                with (
                    patch.object(st, "get_option", side_effect=option),
                    self.assertLogs("mindharmony.public_demo", level=logging.WARNING) as records,
                ):
                    app = AppTest.from_file(str(APP)).run()
                self.assertEqual([item.getMessage() for item in records.records], [code])
                self.assertFalse(app.exception)
                self.assertEqual([error.value for error in app.error], [UNAVAILABLE])
                self.assertFalse(app.get("tab"))

    def test_explicit_error_mode_is_set_before_config_check(self):
        original = st.get_option
        observed = []

        def option(key):
            if key == "client.showErrorDetails":
                observed.append(original(key))
            return original(key)

        for initial in ("none", "false", False):
            with self.subTest(initial=initial):
                try:
                    st.set_option("client.showErrorDetails", initial)
                    self.assertEqual(original("client.showErrorDetails"), initial)
                    with patch.object(st, "get_option", side_effect=option):
                        app = AppTest.from_file(str(APP)).run()
                    self.assertFalse(app.error)
                    self.assertFalse(app.exception)
                finally:
                    st.set_option("client.showErrorDetails", "none")
        self.assertEqual(observed, ["none", "none", "none"])

    def test_effective_none_removes_uncaught_error_details_from_browser_payload(self):
        script = """from public_demo import run
run()
raise RuntimeError("SYNTHETIC_UNCAUGHT_DETAIL")
"""
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            app = AppTest.from_string(script).run()
        self.assertEqual(len(app.exception), 1)
        exception = app.exception[0].proto
        self.assertFalse(exception.type)
        self.assertFalse(exception.stack_trace)
        self.assertNotIn("SYNTHETIC_UNCAUGHT_DETAIL", exception.message)

    def test_set_option_failure_is_generic_and_does_not_initialize(self):
        with (
            patch.object(st, "set_option", side_effect=RuntimeError("SYNTHETIC_SET_OPTION_DETAIL")),
            patch("mind_reset.content.perspectives.registry.get_perspective") as initialize,
            self.assertLogs("mindharmony.public_demo", level="WARNING") as records,
        ):
            app = AppTest.from_file(str(APP)).run()
        initialize.assert_not_called()
        self.assertFalse(app.exception)
        self.assertEqual([error.value for error in app.error], [UNAVAILABLE])
        self.assertEqual([item.getMessage() for item in records.records], ["DEMO_CONFIG_ERROR_DETAILS_REJECTED"])
        self.assertTrue(all(item.exc_info is None for item in records.records))

    def test_rate_limit_is_per_category_and_recovers_after_interval(self):
        with (
            patch("public_demo.monotonic", side_effect=[10, 11, 12, 69, 70]),
            patch.object(st, "error") as public_error,
            self.assertLogs("mindharmony.public_demo", level="WARNING") as records,
        ):
            reject("DEMO_CONFIG_CORS_REJECTED")
            reject("DEMO_CONFIG_CORS_REJECTED")
            reject("DEMO_CONTENT_INIT_FAILED")
            reject("DEMO_CONFIG_CORS_REJECTED")
            reject("DEMO_CONFIG_CORS_REJECTED")
        self.assertEqual([item.getMessage() for item in records.records], [
            "DEMO_CONFIG_CORS_REJECTED", "DEMO_CONTENT_INIT_FAILED", "DEMO_CONFIG_CORS_REJECTED",
        ])
        self.assertEqual(public_error.call_count, 5)

    def test_repeated_requests_from_two_sessions_share_limit(self):
        original = st.get_option
        st.cache_resource.clear()

        def option(key):
            return False if key == "server.enableCORS" else original(key)

        with (
            patch.object(st, "get_option", side_effect=option),
            self.assertLogs("mindharmony.public_demo", level="WARNING") as records,
        ):
            first = AppTest.from_file(str(APP)).run()
            second = AppTest.from_file(str(APP)).run()
            first.run()
        for app in (first, second):
            self.assertEqual([error.value for error in app.error], [UNAVAILABLE])
            self.assertNotIn("four_snapshot", app.session_state)
        self.assertEqual([item.getMessage() for item in records.records], ["DEMO_CONFIG_CORS_REJECTED"])

    def test_build_marker_is_fixed_and_emitted_once_across_sessions(self):
        with (
            patch.object(public_demo_build, "_emitted", False),
            self.assertLogs("mindharmony.build_marker", level="WARNING") as logs,
        ):
            first = AppTest.from_file(str(APP)).run()
            st.cache_resource.clear()
            second = AppTest.from_file(str(APP)).run()
            first.run()

        self.assertEqual([record.getMessage() for record in logs.records], [
            "MINDHARMONY_PUBLIC_DEMO_BUILD=2e8j-50d3d2d-v1 "
            "BASELINE_SHA=50d3d2d9192a21ce355bf9ef2568f49cea7114e7",
        ])
        for app in (first, second):
            self.assertFalse(app.error)
            self.assertFalse(app.exception)
            self.assertNotIn("MINDHARMONY_PUBLIC_DEMO_BUILD", repr(app))

    def test_build_marker_precedes_failure_without_leaking_to_browser(self):
        with (
            patch.object(public_demo_build, "_emitted", False),
            patch("mind_reset.content.perspectives.registry.get_perspective",
                  side_effect=RuntimeError("SYNTHETIC_STARTUP_FAILURE")),
            self.assertLogs("mindharmony", level="WARNING") as logs,
        ):
            app = AppTest.from_file(str(APP)).run()
            app.run()

        self.assertEqual([record.getMessage() for record in logs.records], [
            public_demo_build.BUILD_MARKER, "DEMO_CONTENT_INIT_FAILED",
        ])
        self.assertEqual([error.value for error in app.error], [UNAVAILABLE])
        self.assertFalse(app.exception)
        self.assertNotIn(public_demo_build.BUILD_MARKER, repr(app))

    def test_build_marker_logging_failure_does_not_interrupt_rendering(self):
        with (
            patch.object(public_demo_build, "_emitted", False),
            patch.object(public_demo_build.LOGGER, "warning", side_effect=OSError("synthetic")) as emit,
        ):
            app = AppTest.from_file(str(APP)).run()
            app.run()

        emit.assert_called_once_with(public_demo_build.BUILD_MARKER)
        self.assertFalse(app.error)
        self.assertFalse(app.exception)
