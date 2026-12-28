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

    def test_oversized_sizes_shrink_and_keep_their_shape(self):
        self.assertEqual(info.bounded_frame_size(20000, 10000), (16000, 8000))
        self.assertEqual(info.bounded_frame_size(10000, 40000), (4000, 16000))
        # Sizes within the limit, including the 16K profiles, are unchanged
        self.assertEqual(info.bounded_frame_size(15360, 8640), (15360, 8640))
        self.assertEqual(info.bounded_frame_size(1920, 1080), (1920, 1080))

    def test_applying_an_oversized_profile_bounds_the_project(self):
        from classes.project_data import ProjectDataStore
        profile = openshot.Profile()
        profile.info.description = "Oversized test profile"
        profile.info.width = 20000
        profile.info.height = 10000
        profile.info.fps = openshot.Fraction(30, 1)
        profile.info.display_ratio = openshot.Fraction(2, 1)
        profile.info.pixel_ratio = openshot.Fraction(1, 1)

        store = ProjectDataStore.__new__(ProjectDataStore)
        store._data = {"clips": [], "effects": [], "markers": []}
        store.apply_profile(profile)

        self.assertEqual((store._data["width"], store._data["height"]), (16000, 8000))
        self.assertEqual((store._data["profile_settings"]["width"],
                          store._data["profile_settings"]["height"]), (16000, 8000))
        self.assertEqual(store._data["display_ratio"], {"num": 2, "den": 1})

    @unittest.skipUnless(hasattr(openshot.Settings.Instance(), "MAX_IMAGE_DIMENSION"),
                         "libopenshot has no image size limit")
    def test_limit_matches_libopenshot(self):
        self.assertEqual(openshot.Settings.Instance().MAX_IMAGE_DIMENSION, info.MAX_FRAME_DIMENSION)


if __name__ == "__main__":
    unittest.main()
