"""Verify local layout parsing and dictionary provenance."""

from dataclasses import FrozenInstanceError
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.data.component_dictionary import Component, load_component_dictionary, load_optional_component_dictionary
from scripts.component_resources import coverage, load_component_labels


class ComponentDictionaryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "dictionary.txt"

    def test_parse_immutable_nested_layout_and_fingerprint_exact_bytes(self):
        content = (
            '{"character":"修","decomposition":"⿰亻⿱夂彡"}\n'
            '{"character":"析","decomposition":"⿰木⿻一？"}\n'
            '{"character":"一","decomposition":"？"}\n'
        )
        data = content.encode("utf-8")
        self.path.write_bytes(data)
        dictionary = load_component_dictionary(self.path)
        self.assertEqual(dictionary.sha256, sha256(data).hexdigest())
        self.assertEqual(dictionary.labels["修"], (
            Component("亻", "left", (0,), (0., 0., .5, 1.)),
            Component("夂", "top", (1, 0), (.5, 0., 1., .5)),
            Component("彡", "bottom", (1, 1), (.5, .5, 1., 1.)),
        ))
        self.assertEqual(tuple(part.char for part in dictionary.labels["析"]), ("木",))
        self.assertEqual(dictionary.labels["一"], ())
        with self.assertRaises(TypeError):
            dictionary.labels["修"] = ()
        with self.assertRaises(FrozenInstanceError):
            dictionary.labels["修"][0].char = "山"

        windows_data = content.replace("\n", "\r\n").encode("utf-8-sig")
        self.path.write_bytes(windows_data)
        windows_dictionary = load_component_dictionary(self.path)
        self.assertEqual(windows_dictionary.labels, dictionary.labels)
        self.assertEqual(windows_dictionary.sha256, sha256(windows_data).hexdigest())
        self.assertNotEqual(windows_dictionary.sha256, dictionary.sha256)
        self.assertEqual(load_component_labels(self.path)["修"], list(dictionary.labels["修"]))

    def test_optional_missing_path_and_malformed_file(self):
        self.assertIsNone(load_optional_component_dictionary(None))
        self.assertIsNone(load_optional_component_dictionary(self.path))
        with self.assertRaises(FileNotFoundError):
            load_component_dictionary(self.path)
        self.path.write_text('{"character":"修","decomposition":"⿰亻"}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "dictionary.txt:1"):
            load_optional_component_dictionary(self.path)

    def test_repeated_component_boxes_require_distinct_source_labels(self):
        self.path.write_text(
            '{"character":"棽","decomposition":"⿰木⿰木水"}\n'
            '{"character":"松","decomposition":"⿰木公"}\n'
            '{"character":"林","decomposition":"⿰木木"}\n',
            encoding="utf-8",
        )
        labels = load_component_dictionary(self.path).labels
        single = coverage(labels, ["棽", "棽"], ["林"], min_evidence=2)
        repeated = coverage(labels, ["棽", "松"], ["林"], min_evidence=2)
        self.assertEqual(single["component_and_role"]["target_regions_matched"], 0)
        self.assertEqual(repeated["component_and_role"]["target_regions_matched"], 1)


if __name__ == "__main__":
    unittest.main()
