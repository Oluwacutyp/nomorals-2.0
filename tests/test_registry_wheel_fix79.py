"""fix79: house registry wired into chat menu + wheel carries assets."""
import hashlib
import unittest
from pathlib import Path
from nomorals.core import branding
from nomorals.social.chat.control import public_menu_text
ROOT = Path(__file__).resolve().parents[1]
class RegistryWheelFix79(unittest.TestCase):
    def test_public_menu_carries_house_channels(self):
        text = public_menu_text()
        for key in ("telegram", "whatsapp", "github"):
            link = branding.HOUSE_LINKS[key]
            if link:
                self.assertIn(link, text, key)
        self.assertIn(branding.HOUSE_SIGNATURE, text)
    def test_packaged_house_assets_byte_identical(self):
        for name, rel in branding.HOUSE_ASSETS.items():
            packaged = branding.house_asset_path(name)
            self.assertTrue(Path(packaged).is_file(), name)
            self.assertEqual(hashlib.sha256(Path(packaged).read_bytes()).hexdigest(),
                             hashlib.sha256((ROOT / rel).read_bytes()).hexdigest(), name)
    def test_wheel_and_sdist_config_carry_house_assets(self):
        self.assertIn('"nomorals.core" = ["house_assets/*.png"]', (ROOT / "pyproject.toml").read_text())
        self.assertIn("recursive-include nomorals/core/house_assets *.png", (ROOT / "MANIFEST.in").read_text())
    def test_house_asset_path_unknown_named(self):
        with self.assertRaises(KeyError):
            branding.house_asset_path("nope")
if __name__ == "__main__":
    unittest.main()
