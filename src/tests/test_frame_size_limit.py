"""Projects and exports are limited to the largest image libopenshot builds."""
import os
import unittest

import openshot

from classes import info


class FrameSizeLimitTests(unittest.TestCase):
    def test_every_bundled_profile_fits_the_limit(self):
        # The profile editor and export dialog cap width and height at this size
        profiles_path = os.path.join(info.PATH, "profiles")
        checked = 0
        for name in os.listdir(profiles_path):
            path = os.path.join(profiles_path, name)
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8", errors="ignore") as handle:
                for line in handle:
                    key, _, value = line.strip().partition("=")
                    if key in ("width", "height") and value.isdigit():
                        self.assertLessEqual(int(value), info.MAX_FRAME_DIMENSION, name)
                        checked += 1
        self.assertGreater(checked, 0)

    @unittest.skipUnless(hasattr(openshot.Settings.Instance(), "MAX_IMAGE_DIMENSION"),
                         "libopenshot has no image size limit")
    def test_limit_matches_libopenshot(self):
        self.assertEqual(openshot.Settings.Instance().MAX_IMAGE_DIMENSION, info.MAX_FRAME_DIMENSION)


if __name__ == "__main__":
    unittest.main()
