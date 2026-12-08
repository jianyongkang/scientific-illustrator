"""Write native PowerPoint shapes from a Scientific Illustrator v2 geometry cache."""
import argparse
import hashlib
import json
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE, MSO_CONNECTOR_TYPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Emu, Pt


def element(parent, tag, **attributes):
    child = OxmlElement("a:" + tag)
    for key, value in attributes.items():
        child.set(key, str(value))
    parent.append(child)
    return child


@lru_cache(maxsize=64)
def measurement_font(family, bold, italic):
    core_fonts = {"arial": "arial", "times new roman": "times"}
    compatible_fonts = {"arial": "Liberation Sans", "times new roman": "Liberation Serif"}
    family_key = family.casefold()
    base = core_fonts.get(family_key)
    if base:
        suffix = "bi" if bold and italic else "bd" if bold else "i" if italic else ""
        filename = base + suffix + ".ttf"
    else:
        filename = family
    if base or not (bold or italic):
        try:
            return ImageFont.truetype(filename, 1000)
        except OSError:
            pass

    fontconfig = shutil.which("fc-match")
    if fontconfig:
        style = "Bold Italic" if bold and italic else "Bold" if bold else "Italic" if italic else "Regular"
        families = [family]
        if family_key in compatible_fonts:
            families.append(compatible_fonts[family_key])
        for candidate in families:
            match = subprocess.run(
                [fontconfig, "-f", "%{family}\n%{file}\n", f"{candidate}:style={style}"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.splitlines()
            if len(match) == 2 and candidate.casefold() in {
                name.strip().casefold() for name in match[0].split(",")
            }:
                return ImageFont.truetype(match[1], 1000)

    if not base:
        try:
            return ImageFont.truetype(filename, 1000)
        except OSError:
            pass
    raise ValueError(f"Install the requested font or choose an available font: {family}")


class Canvas:
    def __init__(self, title, view_box, width_in):
        self.presentation = Presentation()
        self.presentation.core_properties.title = title
        self.left, self.top, width, height = view_box
        self.scale = width_in * 72 / width
        self.presentation.slide_width = self.unit(width)
        self.presentation.slide_height = self.unit(height)
        self.slide = self.presentation.slides.add_slide(self.presentation.slide_layouts[6])
        self.slide.background.fill.solid()
        self.slide.background.fill.fore_color.rgb = RGBColor(255, 255, 255)

    def unit(self, value):
        return Emu(round(value * self.scale * 12700))

    def x(self, value):
        return self.unit(value - self.left)

    def y(self, value):
        return self.unit(value - self.top)

    @staticmethod
    def checked_style(atom):
        style = atom["style"]
        if any(style[key] != 1 for key in ("opacity", "fill_opacity", "stroke_opacity")):
            raise ValueError(f"Use solid color for {atom['id']}")
        return style

    def appearance(self, shape, style):
        fill = style["fill_rgb"]
        if fill is not None:
            shape.fill.solid()
            shape.fill.fore_color.rgb = RGBColor(*fill)
        else:
            shape.fill.background()
        stroke = style["stroke_rgb"]
        if stroke is not None and style["stroke_width"] > 0:
            shape.line.color.rgb = RGBColor(*stroke)
            shape.line.width = self.unit(style["stroke_width"])
            line = shape.line._get_or_add_ln()
            line.set("cap", {"butt":"flat","round":"rnd","square":"sq"}[style["linecap"]])
            element(line, {"miter":"miter","round":"round","bevel":"bevel"}[style["linejoin"]])
        else:
            shape.line.fill.background()

    def path(self, atom):
        style = self.checked_style(atom)
        paths = atom["subpaths"]
        points = paths[0]["points"]
        if (len(paths) == 1 and len(points) == 2 and not paths[0]["closed"]
                and style["fill_rgb"] is None and points[0]["right"] == points[0]["anchor"]
                and points[1]["left"] == points[1]["anchor"]):
            (x0, y0), (x1, y1) = (point["anchor"] for point in points)
            shape = self.slide.shapes.add_connector(
                MSO_CONNECTOR_TYPE.STRAIGHT, self.x(x0), self.y(y0), self.x(x1), self.y(y1))
            if style["stroke_rgb"] is not None:
                shape.line.color.rgb = RGBColor(*style["stroke_rgb"])
                shape.line.width = self.unit(style["stroke_width"])
            else:
                shape.line.fill.background()
            return shape

        xy = [tuple(pt[key]) for sub in paths for pt in sub["points"] for key in ("anchor", "left", "right")]
        left, top = (min(axis) for axis in zip(*xy))
        right, bottom = (max(axis) for axis in zip(*xy))
        width, height = max(1, self.unit(right-left)), max(1, self.unit(bottom-top))
        shape = self.slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.RECTANGLE,
                                            self.x(left), self.y(top), width, height)
        properties = shape._element.spPr
        preset = properties.prstGeom
        custom = OxmlElement("a:custGeom")
        properties.replace(preset, custom)
        for tag in ("avLst", "gdLst", "ahLst", "cxnLst"):
            element(custom, tag)
        element(custom, "rect", l="l", t="t", r="r", b="b")
        path_list = element(custom, "pathLst")

        def point(node, coord):
            element(node, "pt", x=self.unit(coord[0]-left), y=self.unit(coord[1]-top))

        for sub in paths:
            segment = element(path_list, "path", w=width, h=height)
            points = sub["points"]
            point(element(segment, "moveTo"), points[0]["anchor"])
            endpoints = points[1:] + ([points[0]] if sub["closed"] else [])
            for previous, current in zip(points, endpoints):
                if previous["right"] == previous["anchor"] and current["left"] == current["anchor"]:
                    point(element(segment, "lnTo"), current["anchor"])
                else:
                    curve = element(segment, "cubicBezTo")
                    for coord in (previous["right"], current["left"], current["anchor"]):
                        point(curve, coord)
            if sub["closed"]:
                element(segment, "close")
        self.appearance(shape, style)
        return shape

    def text(self, atom):
        style = self.checked_style(atom)
        size = atom["font_size"]
        bold = atom["font_weight"] in {"bold", "600", "700", "800", "900"}
        italic = atom["font_style"] in {"italic", "oblique"}
        family = atom["font_family"]
        font = measurement_font(family, bold, italic)
        advance = font.getlength(atom["text"]) * size / 1000
        box_width = advance + 8
        align = atom["text_anchor"]
        x, baseline = atom["position"]
        left = x - {"start": 0, "middle": box_width/2, "end": box_width}[align]
        shape = self.slide.shapes.add_textbox(self.x(left), self.y(baseline-size*.946),
                                             self.unit(box_width), self.unit(1.35*size))
        shape.rotation = atom["rotation"]
        frame = shape.text_frame
        frame.margin_top = frame.margin_bottom = frame.margin_left = frame.margin_right = 0
        frame.word_wrap = False
        frame.vertical_anchor = MSO_ANCHOR.TOP
        frame.auto_size = MSO_AUTO_SIZE.NONE
        para = frame.paragraphs[0]
        para.alignment = {"start":PP_ALIGN.LEFT, "middle":PP_ALIGN.CENTER, "end":PP_ALIGN.RIGHT}[align]
        para.space_before = para.space_after = Pt(0)
        run = para.add_run()
        run.text = atom["text"]
        run.font.name = family
        run.font.size = self.unit(size)
        run.font.bold = bold
        run.font.italic = italic
        run.font.color.rgb = RGBColor(*style["fill_rgb"])
        return shape


def read_cache(master, cache):
    manifest = json.loads((cache / "geometry-cache.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == 2, "Expected Scientific Illustrator v2"
    sha = hashlib.sha256(master.read_bytes()).hexdigest()
    if sha != manifest["source"]["sha256"]:
        raise ValueError("Master SVG changed. Rebuild the cache.")
    all_atoms = []
    for index, entry in enumerate(manifest["batches"]):
        batch = json.loads((cache / entry["file"]).read_text(encoding="utf-8"))
        if (batch["batch_index"], batch["cache_id"], batch["source_sha256"]) != (index, manifest["cache_id"], sha):
            raise ValueError(f"Batch {index} belongs to a different cache revision")
        if len(batch["atoms"]) != entry["atom_count"]:
            raise ValueError(f"Incomplete batch {index}")
        all_atoms.extend(batch["atoms"])
    if len(all_atoms) != manifest["stats"]["atoms"] or any(
        atom["paint_index"] != index for index, atom in enumerate(all_atoms)
    ):
        raise ValueError("Cache has missing or unordered atoms")
    return manifest, all_atoms


def render(master, cache, output, width_in):
    manifest, atoms = read_cache(master, cache)
    canvas = Canvas(output.stem, manifest["source"]["viewBox"], width_in)
    for atom in atoms:
        if atom["type"] == "path":
            shape = canvas.path(atom)
        elif atom["type"] == "text":
            shape = canvas.text(atom)
        else:
            raise ValueError(f"Unsupported atom type: {atom['type']}")
        theme_style = shape._element.find(qn("p:style"))
        if theme_style is not None:
            shape._element.remove(theme_style)
        label = atom["source_id"] or atom["id"]
        shape.name = " / ".join(atom.get("group_path", []) + [label])
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, suffix=".pptx", delete=False) as staging:
        temporary = Path(staging.name)
    try:
        canvas.presentation.save(temporary)
        slide = Presentation(temporary).slides[0]
        written = [s for s in slide.shapes if s.has_text_frame and s.text]
        expected = [a["text"] for a in atoms if a["type"] == "text"]
        if (len(slide.shapes) != len(atoms) or [s.text for s in written] != expected
                or any(s.shape_type == MSO_SHAPE_TYPE.PICTURE for s in slide.shapes)):
            raise ValueError("PowerPoint native-object check failed")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"PowerPoint saved: {len(atoms)-len(expected)} native paths, {len(expected)} editable text objects")


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("master", type=Path)
    args.add_argument("cache", type=Path)
    args.add_argument("output", type=Path)
    args.add_argument("--width-in", type=float, default=13.3333)
    args = args.parse_args()
    render(args.master, args.cache, args.output, args.width_in)


if __name__ == "__main__":
    main()
