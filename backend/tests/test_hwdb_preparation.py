"""Guard GNT parsing and dataset split against real-file edge cases."""

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from prepare_hwdb_personal_style import GNT_HEADER, gb2312_level_one, read_selected


class HwdbPreparationTests(unittest.TestCase):
    def test_first_nonblank_label_keeps_original_orientation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "1001-f.gnt"
            ink = np.full((3, 7), 255, dtype=np.uint8)
            ink[1:, 4] = 0
            blank = np.full_like(ink, 255)
            with path.open("wb") as stream:
                for image in (blank, ink, ink[:, ::-1]):
                    bitmap = image.tobytes()
                    stream.write(GNT_HEADER.pack(GNT_HEADER.size + len(bitmap),
                                                 "勾".encode("gb2312"), 7, 3))
                    stream.write(bitmap)
            result = read_selected(path, {"勾"})
            np.testing.assert_array_equal(result["勾"], ink)

    def test_encoding_range_provides_3755_unique_labels(self):
        labels = list(gb2312_level_one())
        self.assertEqual(len(labels), 3755)
        self.assertEqual(len(set(labels)), len(labels))


if __name__ == "__main__":
    unittest.main()
