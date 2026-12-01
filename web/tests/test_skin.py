"""A skin is a set of `:root` variables (DESIGN.md): no rule of a stylesheet may fix a look the variables should decide."""
import glob
import os
import re
import unittest

STATIC = os.path.join(os.path.dirname(__file__), "..", "app", "static")
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
SHAPE_PX = re.compile(r"border-radius:[^;}]*?(?<![\w(*] )\b\d+(?:\.\d+)?px(?! \* var\(--round\))")
FIXED_BLUR = re.compile(r"blur\(\s*\d+(?:\.\d+)?px\s*\)")
ALLOWED = ("mask", "background: #fff")   # masks only use alpha; the page of a PDF is white in every skin


def rules(text: str):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    for found in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        yield " ".join(found.group(1).split()), found.group(2)


class SkinTest(unittest.TestCase):
    def test_no_rule_fixes_a_colour_a_curve_or_a_shape(self):
        problems = []
        for path in sorted(glob.glob(os.path.join(STATIC, "*.css"))):
            name = os.path.basename(path)
            if name == "xterm.css":   # the terminal's own file
                continue
            for selector, body in rules(open(path, encoding="utf-8").read()):
                if ":root" in selector or selector.startswith("@supports"):
                    continue
                for declaration in body.split(";"):
                    declaration = " ".join(declaration.split())
                    if not declaration or any(word in declaration for word in ALLOWED) or declaration.startswith("--"):
                        continue
                    if COLOUR.search(declaration):
                        problems.append(f"{name}: {selector[:40]}: colour in `{declaration[:70]}`")
                    if "cubic-bezier(" in declaration:
                        problems.append(f"{name}: {selector[:40]}: curve in `{declaration[:70]}`")
                    if FIXED_BLUR.search(declaration) and int(re.search(r"blur\(\s*(\d+)", declaration).group(1)) >= 10:
                        problems.append(f"{name}: {selector[:40]}: blur in `{declaration[:70]}`")
                    if "border-radius" in declaration and re.search(r"(?<![\w.])\d+(?:\.\d+)?px(?! \* var)", declaration):
                        problems.append(f"{name}: {selector[:40]}: radius in `{declaration[:70]}`")
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
