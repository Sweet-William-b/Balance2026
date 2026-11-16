"""Evidence file names survive Chinese directories on Windows."""
from pathlib import Path
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.image_io import write_image


class EvidenceImageTests(unittest.TestCase):
    def test_unicode_filename_and_pixels(self):
        import cv2
        import numpy as np
        with tempfile.TemporaryDirectory() as folder:
            parent=Path(folder)/'中文 证据';parent.mkdir()
            path=parent/'读数.png';image=np.arange(300,dtype=np.uint8).reshape(10,10,3)
            write_image(path,image)
            self.assertTrue(path.is_file())
            decoded=cv2.imdecode(np.frombuffer(path.read_bytes(),dtype=np.uint8),cv2.IMREAD_COLOR)
            self.assertTrue(np.array_equal(decoded,image))


if __name__=='__main__':unittest.main()
