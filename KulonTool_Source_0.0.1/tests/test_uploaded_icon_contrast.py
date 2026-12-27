import unittest

from PIL import Image, ImageDraw

from ui.icons import _uploaded_icon_image


class UploadedIconContrastTests(unittest.TestCase):
    def test_white_artwork_gets_dark_outline_only_on_light_selected_menu(self):
        uploaded = Image.new('RGBA', (16, 16))
        ImageDraw.Draw(uploaded).rectangle((7, 3, 8, 12), fill='white')

        selected = _uploaded_icon_image(uploaded, '#17634a', 22)
        normal = _uploaded_icon_image(uploaded, '#ffffff', 22)

        self.assertEqual(selected.getpixel((9, 8))[:3], (23, 99, 74))
        self.assertGreater(selected.getpixel((9, 8))[3], 0)
        self.assertEqual(normal.getpixel((9, 8))[3], 0)
        self.assertEqual(selected.getpixel((10, 8))[:3], (255, 255, 255))


if __name__ == '__main__':
    unittest.main()
