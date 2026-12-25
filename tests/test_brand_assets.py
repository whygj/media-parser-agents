# -*- coding: utf-8 -*-
"""标志和网站图标：同一副朱印方章，字母是轮廓不是字，颜色取自纸墨色阶，不依赖任何外部资源。"""
import json
import os
import re
import unittest
import xml.etree.ElementTree as ElementTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGO = os.path.join(ROOT, "static", "images", "logo.svg")
FAVICON = os.path.join(ROOT, "static", "favicon.svg")
SVG = "{http://www.w3.org/2000/svg}"
COLOUR_ATTRIBUTES = ("fill", "stroke")


def palette():
    with open(os.path.join(ROOT, "frontend", "tailwind", "palette.json"), encoding="utf-8") as handle:
        return json.load(handle)


def drawing(path):
    """去掉 <svg …> 根标签上的宽高和说明，剩下的是图本身。"""
    root = ElementTree.parse(path).getroot()
    return root, [ElementTree.tostring(child) for child in root]


class SealAssetsTest(unittest.TestCase):
    def test_favicon_is_the_same_drawing_as_the_logo(self):
        logo, logo_parts = drawing(LOGO)
        favicon, favicon_parts = drawing(FAVICON)
        self.assertEqual(logo_parts, favicon_parts, "网站图标和标志不是同一副图")
        self.assertEqual(logo.get("viewBox"), "0 0 96 96")
        self.assertEqual(favicon.get("viewBox"), "0 0 96 96")

    def test_letters_are_outlines_not_live_text(self):
        """<text> 靠系统字体渲染，换台机器字形就走样；刻的是轮廓。"""
        for path in (LOGO, FAVICON):
            root = ElementTree.parse(path).getroot()
            tags = {element.tag.replace(SVG, "") for element in root.iter()}
            self.assertNotIn("text", tags, f"{os.path.basename(path)} 里还有靠字体渲染的文字")
            for element in root.iter():
                for name, value in element.attrib.items():
                    self.assertNotRegex(name + value, r"font-|font=", "标志不该依赖字体")

    def test_only_ink_from_the_palette(self):
        colours = palette()
        allowed = {colours["yin"]["600"].lower(), colours["zhong"]["50"].lower()}
        for path in (LOGO, FAVICON):
            used = {value.lower() for element in ElementTree.parse(path).getroot().iter()
                    for name, value in element.attrib.items()
                    if name in COLOUR_ATTRIBUTES and value.lower() != "none"}
            self.assertEqual(used - allowed, set(), f"{os.path.basename(path)} 用了纸墨色阶以外的颜色")
            self.assertEqual(used, allowed, "印色和纸色都要用到：朱底、纸色的框和字")

    def test_nothing_loaded_from_outside(self):
        for path in (LOGO, FAVICON):
            with open(path, encoding="utf-8") as handle:
                source = handle.read()
            for forbidden in (r"<image", r"<script", r"<style", r"<use", r"href=", r"url\(", r"@import"):
                self.assertNotRegex(source, forbidden, f"{os.path.basename(path)} 里有 {forbidden}")
            self.assertNotRegex(source, r"https?://(?!www\.w3\.org/2000/svg)", "标志里不该有外部地址")


if __name__ == "__main__":
    unittest.main()
