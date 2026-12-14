"""Unit tests for roster loading and label-to-name mapping (speakers.py).

Change add-speaker-turns-to-batch-pipeline, tasks 6.1-6.2: the roster maps
detected labels to names by order of first appearance and is never validated;
mismatches (fewer or more names than labels) complete normally; a roster
supplied while detection is disabled is accepted and ignored.
"""

import json
import tempfile
import unittest
from pathlib import Path

from voice_knowledge_lab.schemas import SpeakerSpan
from voice_knowledge_lab.speakers import (
    build_attribution,
    labels_in_order,
    load_roster,
    resolve_label_to_name,
)
from voice_knowledge_lab.turns import CONSTANT_SPEAKER_LABEL


def span(start: float, label: str) -> SpeakerSpan:
    return SpeakerSpan(start_seconds=start, end_seconds=start + 1.0, label=label)


class RosterFileTestBase(unittest.TestCase):
    def write_roster(self, payload) -> str:
        tmp = tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8"
        )
        json.dump(payload, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return tmp.name


class TestLoadRoster(RosterFileTestBase):
    def test_object_form(self):
        path = self.write_roster({"names": ["Ana", "Bea"]})
        roster = load_roster(path)
        self.assertEqual(roster.names, ["Ana", "Bea"])

    def test_bare_list_form(self):
        path = self.write_roster(["Ana", "Bea"])
        self.assertEqual(load_roster(path).names, ["Ana", "Bea"])

    def test_none_path_is_no_roster(self):
        self.assertIsNone(load_roster(None))

    def test_malformed_names_rejected(self):
        path = self.write_roster({"names": "not-a-list"})
        with self.assertRaises(ValueError):
            load_roster(path)


class TestLabelMapping(unittest.TestCase):
    """Task 6.1: order-of-first-appearance mapping, mismatches never fail."""

    def test_matching_roster(self):
        spans = [span(20.0, "SPEAKER_B"), span(0.0, "SPEAKER_A"), span(40.0, "SPEAKER_C")]
        from voice_knowledge_lab.schemas import SpeakerRoster

        order = labels_in_order(spans)
        self.assertEqual(order, ["SPEAKER_A", "SPEAKER_B", "SPEAKER_C"])
        mapping = resolve_label_to_name(order, SpeakerRoster(names=["Ana", "Bea", "Cy"]))
        self.assertEqual(
            mapping,
            {"SPEAKER_A": "Ana", "SPEAKER_B": "Bea", "SPEAKER_C": "Cy"},
        )

    def test_fewer_names_than_labels_completes_normally(self):
        from voice_knowledge_lab.schemas import SpeakerRoster

        order = ["SPEAKER_A", "SPEAKER_B", "SPEAKER_C"]
        mapping = resolve_label_to_name(order, SpeakerRoster(names=["Ana", "Bea"]))
        self.assertEqual(
            mapping,
            {"SPEAKER_A": "Ana", "SPEAKER_B": "Bea", "SPEAKER_C": "SPEAKER_C"},
        )

    def test_more_names_than_labels_completes_normally(self):
        from voice_knowledge_lab.schemas import SpeakerRoster

        order = ["SPEAKER_A", "SPEAKER_B"]
        mapping = resolve_label_to_name(
            order, SpeakerRoster(names=["Ana", "Bea", "Cy", "Di"])
        )
        self.assertEqual(mapping, {"SPEAKER_A": "Ana", "SPEAKER_B": "Bea"})

    def test_no_roster_is_identity(self):
        order = ["SPEAKER_A", "SPEAKER_B"]
        self.assertEqual(
            resolve_label_to_name(order, None),
            {"SPEAKER_A": "SPEAKER_A", "SPEAKER_B": "SPEAKER_B"},
        )

    def test_empty_roster_is_identity(self):
        from voice_knowledge_lab.schemas import SpeakerRoster

        self.assertEqual(
            resolve_label_to_name(["SPEAKER_A"], SpeakerRoster(names=[])),
            {"SPEAKER_A": "SPEAKER_A"},
        )


class TestBuildAttribution(unittest.TestCase):
    """Tasks 6.2/6.3: detection status and roster-ignored-when-disabled."""

    def test_ok_status_maps_roster(self):
        from voice_knowledge_lab.schemas import SpeakerRoster

        spans = [span(0.0, "SPEAKER_A"), span(10.0, "SPEAKER_B")]
        attribution = build_attribution("ok", spans, SpeakerRoster(names=["Ana", "Bea"]))
        self.assertEqual(attribution.detection_status, "ok")
        self.assertEqual(attribution.detected_label_count, 2)
        self.assertEqual(
            attribution.label_to_name, {"SPEAKER_A": "Ana", "SPEAKER_B": "Bea"}
        )

    def test_disabled_ignores_supplied_roster(self):
        # Task 6.2: a roster supplied while detection is disabled is accepted
        # and ignored; the output carries the constant label.
        from voice_knowledge_lab.schemas import SpeakerRoster

        attribution = build_attribution("disabled", None, SpeakerRoster(names=["Ana"]))
        self.assertEqual(attribution.detection_status, "disabled")
        self.assertFalse(attribution.detection_enabled)
        self.assertEqual(
            attribution.label_to_name,
            {CONSTANT_SPEAKER_LABEL: CONSTANT_SPEAKER_LABEL},
        )

    def test_unavailable_records_failure_reason(self):
        attribution = build_attribution(
            "unavailable", None, None, failure_reason="missing HF token"
        )
        self.assertTrue(attribution.detection_enabled)  # was enabled, failed
        self.assertEqual(attribution.detection_status, "unavailable")
        self.assertEqual(attribution.failure_reason, "missing HF token")
        self.assertEqual(
            attribution.label_to_name,
            {CONSTANT_SPEAKER_LABEL: CONSTANT_SPEAKER_LABEL},
        )


if __name__ == "__main__":
    unittest.main()