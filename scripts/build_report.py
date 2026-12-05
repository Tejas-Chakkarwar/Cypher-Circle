from __future__ import annotations

import json
import re
import subprocess
import sys
import textwrap
from functools import lru_cache
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import BaseDocTemplate, Frame, HRFlowable, Image as PdfImage, ListFlowable, KeepTogether, ListItem, PageBreak, PageTemplate, Paragraph, Preformatted, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
REPORT = ROOT / "docs" / "report"
DIAGRAMS = REPORT / "diagrams"
TEMPLATE = REPORT / "report.template.md"
MARKDOWN = REPORT / "report.md"
PDF = REPORT / "report.pdf"
LOG = ROOT / "data/processed/preprocess_log.json"

REQUIRED_LOG_FIELDS = {
    "archive_sha256", "users", "edges_final", "circles", "memberships",
    "egos_total", "egos_selected", "edges_from_ego_files", "ego_edges_added",
    "self_loops_dropped", "duplicates_dropped", "dangling_dropped",
    "circles_raw", "circles_dropped_small", "users_without_circle",
    "demo_search_term", "demo_search_matches", "demo_users", "faker_version",
    "seed", "processed_files",
}
COUNT_FIELDS = {
    "users", "edges_final", "circles", "memberships", "egos_total", "egos_selected",
    "edges_from_ego_files", "ego_edges_added", "self_loops_dropped", "duplicates_dropped",
    "dangling_dropped", "circles_raw", "circles_dropped_small", "users_without_circle",
    "demo_search_matches",
}
DEMO_USER_FIELDS = {
    "busy_user", "busy_user_rule", "busy_user_network_recommendations",
    "mutual_partner", "no_circle_user",
}
PROCESSED_FILE_NAMES = {"users.csv", "follows.csv", "circles.csv", "memberships.csv"}
DEMO_USER_RULES = {"0.20", "0.10", "top_followers"}
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")

FONT_CANDIDATES = {
    False: (
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        Path("/Library/Fonts/Arial.ttf"),
        Path.home() / "Library/Fonts/Arial.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
        Path("/usr/share/fonts/opentype/noto/NotoSans-Regular.ttf"),
    ),
    True: (
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
        Path("/Library/Fonts/Arial Bold.ttf"),
        Path.home() / "Library/Fonts/Arial Bold.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"),
        Path("/usr/share/fonts/opentype/noto/NotoSans-Bold.ttf"),
    ),
}
# Use-case numbers follow the professor's assignment (UC-1 to UC-13).
UC_QUERIES = {
    "UC-1": ["GET_TOP_CIRCLES", "CIRCLE_EXISTS", "CHECK_REGISTRATION_CONFLICTS", "CREATE_USER_WITH_CIRCLES"],
    "UC-2": ["GET_AUTH_BY_USERNAME"],
    "UC-3": ["GET_PROFILE"],
    "UC-4": ["USER_EXISTS", "CHECK_EMAIL_IN_USE", "UPDATE_PROFILE", "CLEAR_BIO", "CLEAR_LOCATION", "GET_PROFILE"],
    "UC-5": ["USER_EXISTS", "FOLLOW_USER"], "UC-6": ["USER_EXISTS", "UNFOLLOW_USER"],
    "UC-7": ["USER_EXISTS", "COUNT_CONNECTIONS", "GET_FOLLOWING", "GET_FOLLOWERS"],
    "UC-8": ["USER_EXISTS", "COUNT_MUTUAL_FOLLOWING", "GET_MUTUAL_FOLLOWING", "GET_RELATIONSHIP_STATUS"],
    "UC-9": ["USER_EXISTS", "RECOMMEND_BY_NETWORK"],
    "UC-10": ["COUNT_USERS", "GET_ALL_USERS"],
    "UC-11": ["SEARCH_USERS"],
    "UC-12": ["GET_POPULAR_USERS"],
    "UC-13": ["USER_EXISTS", "FIND_SHORTEST_FOLLOW_PATH"],
}
UC_NAMES = {
    "UC-1": "User registration", "UC-2": "User login", "UC-3": "View profile",
    "UC-4": "Edit profile", "UC-5": "Follow another user", "UC-6": "Unfollow a user",
    "UC-7": "View following and followers", "UC-8": "Mutual connections",
    "UC-9": "Friend recommendations", "UC-10": "View all users",
    "UC-11": "Search users", "UC-12": "Explore popular users",
    "UC-13": "Find degrees of separation",
}


def load_log(path: Path = LOG) -> dict[str, Any]:
    if not path.is_file():
        raise RuntimeError(f"required preprocessing log is missing: {path}. Run make data first.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"could not read preprocessing log: {path}") from exc
    if not isinstance(data, dict):
        raise RuntimeError("preprocessing log must contain a JSON object")
    missing = sorted(REQUIRED_LOG_FIELDS - set(data))
    if missing:
        raise RuntimeError("preprocessing log is missing fields: " + ", ".join(missing))
    for field in COUNT_FIELDS:
        value = data[field]
        if type(value) is not int or value < 0:
            raise RuntimeError(f"preprocessing log field {field!r} must be a non-negative integer")
    if not isinstance(data["archive_sha256"], str) or not SHA256_PATTERN.fullmatch(data["archive_sha256"]):
        raise RuntimeError("preprocessing log field 'archive_sha256' must be a 64-character lowercase SHA-256")
    if not isinstance(data["faker_version"], str) or not data["faker_version"].strip():
        raise RuntimeError("preprocessing log field 'faker_version' must be a non-empty string")
    if type(data["seed"]) is not int:
        raise RuntimeError("preprocessing log field 'seed' must be an integer")
    if not isinstance(data["demo_search_term"], str) or not data["demo_search_term"].strip():
        raise RuntimeError("preprocessing log field 'demo_search_term' must be a non-empty string")
    if not isinstance(data["demo_users"], dict):
        raise RuntimeError("preprocessing log has an invalid demo_users section")
    missing_demo = sorted(DEMO_USER_FIELDS - set(data["demo_users"]))
    if missing_demo:
        raise RuntimeError("demo_users is missing fields: " + ", ".join(missing_demo))
    demo = data["demo_users"]
    if not isinstance(demo["busy_user"], str) or not demo["busy_user"].strip():
        raise RuntimeError("demo_users.busy_user must be a non-empty string")
    if not isinstance(demo["busy_user_rule"], str) or demo["busy_user_rule"] not in DEMO_USER_RULES:
        raise RuntimeError("demo_users.busy_user_rule has an invalid value")
    if type(demo["busy_user_network_recommendations"]) is not int or demo["busy_user_network_recommendations"] < 0:
        raise RuntimeError("demo_users.busy_user_network_recommendations must be a non-negative integer")
    for field in ("mutual_partner", "no_circle_user"):
        if demo[field] is not None and (not isinstance(demo[field], str) or not demo[field].strip()):
            raise RuntimeError(f"demo_users.{field} must be a username or null")
    if not isinstance(data["processed_files"], dict) or set(data["processed_files"]) != PROCESSED_FILE_NAMES:
        raise RuntimeError("preprocessing log processed_files must contain the four processed CSV files")
    if any(not isinstance(value, str) or not SHA256_PATTERN.fullmatch(value) for value in data["processed_files"].values()):
        raise RuntimeError("preprocessing log processed_files must contain 64-character lowercase SHA-256 values")
    return data


def num(value: Any) -> str:
    return f"{int(value):,}"


def unit_result() -> str:
    result = subprocess.run([sys.executable, "-m", "pytest", "-m", "not integration", "-q"], cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError("unit tests must pass before report build:\n" + result.stdout + result.stderr)
    summary = next((line.strip() for line in reversed(result.stdout.splitlines()) if "passed" in line), "unit tests passed")
    # Omit pytest's elapsed time so report.md and the package remain stable
    # across otherwise identical builds.
    return re.sub(r"\s+in\s+\d+(?:\.\d+)?s$", "", summary)


def live_counts() -> tuple[dict[str, int] | None, str]:
    try:
        from cyphercircle.config import load_settings
        from cyphercircle.db import Database
        from cyphercircle.queries import VERIFY_COUNTS
        db = Database(load_settings())
        try:
            rows, _ = db.read("VERIFY_COUNTS", VERIFY_COUNTS)
        finally:
            db.close()
        if not rows:
            return None, "Live Neo4j VERIFY_COUNTS returned no row."
        return {key: int(rows[0][key]) for key in ("users", "follows", "circles", "memberships")}, "Live Neo4j VERIFY_COUNTS was captured during this build."
    except Exception:
        return None, "Live Neo4j VERIFY_COUNTS was unavailable; run make up and make load, then rebuild the report."


def tick() -> str:
    return chr(96)


def md_table(rows: list[tuple[str, Any]]) -> str:
    mark = tick()
    return "| Field | Value |\n|---|---|\n" + "\n".join(f"| {mark}{key}{mark} | {value} |" for key, value in rows)


def query_block(name: str, query: str) -> str:
    mark = tick()
    fence = mark * 3
    return f"### {mark}{name}{mark}\n\n{fence}cypher\n{query}\n{fence}"


def query_code(name: str) -> str:
    """Return one named query from cyphercircle/queries.py as a Cypher code block."""
    from cyphercircle import queries
    query = getattr(queries, name, None)
    if not isinstance(query, str):
        raise RuntimeError(f"report references an unknown query: {name}")
    fence = tick() * 3
    return f"{fence}cypher\n// {name}\n{query}\n{fence}"


def query_text(names_by_uc: dict[str, list[str]]) -> str:
    from cyphercircle import queries
    blocks = []
    for uc, names in names_by_uc.items():
        blocks.append(f"### {uc} - {UC_NAMES[uc]}")
        blocks.extend(query_block(name, getattr(queries, name)) for name in names)
    return "\n\n".join(blocks)


def render(data: dict[str, Any], tests: str, counts: dict[str, int] | None, live_note: str) -> str:
    demo = data["demo_users"]
    mark = tick()
    from cyphercircle import queries
    schema_names = [
        "CREATE_USER_USERNAME_CONSTRAINT", "CREATE_USER_EMAIL_CONSTRAINT",
        "CREATE_USER_SOURCE_ID_CONSTRAINT", "CREATE_CIRCLE_ID_CONSTRAINT",
        "CREATE_USER_NAME_TEXT_INDEX", "CREATE_USER_USERNAME_TEXT_INDEX",
        "LOAD_CIRCLES", "LOAD_USERS", "LOAD_MEMBERSHIPS", "LOAD_FOLLOWS", "VERIFY_COUNTS",
    ]
    schema = "\n\n".join(query_block(name, getattr(queries, name)) for name in schema_names)
    replacements = {
        "{{PROCESSED_COUNTS}}": md_table([("users", num(data["users"])), ("follows", num(data["edges_final"])), ("circles", num(data["circles"])), ("memberships", num(data["memberships"]))]),
        "{{LIVE_COUNTS}}": md_table([(key, num(value)) for key, value in counts.items()]) if counts else live_note,
        "{{DEMO_VALUES}}": md_table([
            ("busy_user", f"{mark}{demo.get('busy_user')}{mark}"), ("busy_user_rule", f"{mark}{demo.get('busy_user_rule')}{mark}"),
            ("busy_user_network_recommendations", num(demo.get("busy_user_network_recommendations", 0))),
            ("mutual_partner", f"{mark}{demo.get('mutual_partner')}{mark}"), ("no_circle_user", f"{mark}{demo.get('no_circle_user')}{mark}"),
            ("demo_search_term", f"{mark}{data['demo_search_term']}{mark}"), ("demo_search_matches", num(data["demo_search_matches"])),
        ]),
        "{{PROCESSED_HASHES}}": md_table([(name, f"{mark}{value}{mark}") for name, value in sorted(data["processed_files"].items())]),
        "{{UNIT_RESULT}}": tests, "{{SCHEMA_QUERY_DETAILS}}": schema, "{{UC_QUERY_DETAILS}}": query_text(UC_QUERIES),
        "{{ARCHIVE_SHA256}}": f"{mark}{data['archive_sha256']}{mark}", "{{EGOS_TOTAL}}": num(data["egos_total"]),
        "{{EGOS_SELECTED}}": num(data["egos_selected"]), "{{EDGES_FROM_FILES}}": num(data["edges_from_ego_files"]),
        "{{EGO_EDGES_ADDED}}": num(data["ego_edges_added"]), "{{SELF_LOOPS_DROPPED}}": num(data["self_loops_dropped"]),
        "{{DUPLICATES_DROPPED}}": num(data["duplicates_dropped"]), "{{DANGLING_DROPPED}}": num(data["dangling_dropped"]),
        "{{CIRCLES_RAW}}": num(data["circles_raw"]), "{{CIRCLES_DROPPED}}": num(data["circles_dropped_small"]),
        "{{USERS_WITHOUT_CIRCLE}}": num(data["users_without_circle"]), "{{FAKER_VERSION}}": f"{mark}{data['faker_version']}{mark}",
        "{{SEED}}": f"{mark}{data['seed']}{mark}",
    }
    rendered = TEMPLATE.read_text(encoding="utf-8")
    for old, new in replacements.items():
        rendered = rendered.replace(old, new)
    rendered = re.sub(r"\{\{QUERY:([A-Z_]+)\}\}", lambda match: query_code(match.group(1)), rendered)
    unresolved = sorted(set(re.findall(r"\{\{[^}]+\}\}", rendered)))
    if unresolved:
        raise RuntimeError("unresolved report placeholders: " + ", ".join(unresolved))
    return rendered


@lru_cache(maxsize=None)
def image_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES[bold]:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    # Pillow normally provides a FreeType-backed Aileron fallback. The sized
    # API also keeps the fallback readable when no system font is available.
    return ImageFont.load_default(size=size)


INK = "#1a1a1a"
NODE_FILL = "#f4f4f4"


def diagram_box(draw: ImageDraw.ImageDraw, coords: tuple[int, int, int, int], title: str, body: str, fill: str) -> None:
    draw.rounded_rectangle(coords, radius=14, fill=NODE_FILL, outline=INK, width=3)
    x1, y1, x2, _ = coords
    draw.text((x1 + 18, y1 + 14), title, font=image_font(27, True), fill=INK)
    width = max(16, (x2 - x1 - 36) // 14)
    draw.multiline_text((x1 + 18, y1 + 62), "\n".join(textwrap.wrap(body, width=width)), font=image_font(20), fill=INK, spacing=4)


def property_box(draw: ImageDraw.ImageDraw, coords: tuple[int, int, int, int], title: str, lines: list[str], fill: str) -> None:
    """Draw a node box with a bold label header and one property per line."""
    draw.rounded_rectangle(coords, radius=14, fill=NODE_FILL, outline=INK, width=3)
    x1, y1, x2, _ = coords
    draw.text((x1 + 22, y1 + 16), title, font=image_font(30, True), fill=INK)
    draw.line([(x1 + 3, y1 + 64), (x2 - 3, y1 + 64)], fill=INK, width=2)
    for index, line in enumerate(lines):
        draw.text((x1 + 22, y1 + 80 + index * 31), line, font=image_font(21), fill=INK)


def label(draw: ImageDraw.ImageDraw, position: tuple[int, int], text: str) -> None:
    font = image_font(22, True)
    width = draw.textlength(text, font=font)
    x, y = position
    draw.rectangle((x - 10, y - 6, x + width + 10, y + 32), fill="#ffffff")
    draw.text((x, y), text, font=font, fill=INK)


def diagram_arrow(draw: ImageDraw.ImageDraw, start: tuple[int, int], end: tuple[int, int], label: str = "") -> None:
    draw.line([start, end], fill=INK, width=4)
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = max((dx * dx + dy * dy) ** 0.5, 1)
    ux, uy = dx / length, dy / length
    left = (int(end[0] - 18 * ux + 10 * uy), int(end[1] - 18 * uy - 10 * ux))
    right = (int(end[0] - 18 * ux - 10 * uy), int(end[1] - 18 * uy + 10 * ux))
    draw.polygon([end, left, right], fill=INK)
    if label:
        draw.text(((start[0] + end[0]) // 2 + 8, (start[1] + end[1]) // 2 - 27), label, font=image_font(18, True), fill=INK)


def save_diagram(name: str, size: tuple[int, int], painter: Any) -> None:
    image = Image.new("RGB", size, "#ffffff")
    draw = ImageDraw.Draw(image)
    painter(draw)
    # Trim the unused margin; the figure caption in the report names the diagram.
    from PIL import ImageChops
    box = ImageChops.difference(image, Image.new("RGB", size, "#ffffff")).getbbox()
    if box:
        image = image.crop((max(box[0] - 24, 0), max(box[1] - 24, 0), min(box[2] + 24, size[0]), min(box[3] + 24, size[1])))
    image.save(DIAGRAMS / f"{name}.png", format="PNG", optimize=False)


def build_diagrams() -> None:
    DIAGRAMS.mkdir(parents=True, exist_ok=True)

    def schema(draw: ImageDraw.ImageDraw) -> None:
        user_lines = [
            "username: String  (unique)", "email: String  (unique)", "name: String",
            "name_lc: String  (text index)", "password_hash: String  (bcrypt)",
            "bio: String?", "location: String?", "joined_at: DateTime",
            "updated_at: DateTime?", "source_id: Integer  (unique, SNAP id)",
            "source: 'snap' | 'app'",
        ]
        property_box(draw, (60, 150, 560, 590), ":User", user_lines, "#dbeafe")
        property_box(draw, (1140, 150, 1640, 590), ":User", user_lines, "#dbeafe")
        property_box(draw, (600, 690, 1100, 930), ":Circle", [
            "circle_id: String  (unique)", "name: String", "source_label: String",
            "owner_source_id: Integer", "source: 'snap'",
        ], "#dcfce7")
        diagram_arrow(draw, (560, 300), (1140, 300))
        label(draw, (650, 245), "FOLLOWS  { since: DateTime }")
        diagram_arrow(draw, (310, 590), (640, 760))
        label(draw, (300, 650), "IN_CIRCLE")
        diagram_arrow(draw, (1390, 590), (1060, 760))
        label(draw, (1250, 650), "IN_CIRCLE")

    def architecture(draw: ImageDraw.ImageDraw) -> None:
        diagram_box(draw, (40, 150, 330, 340), "Rich CLI", "python -m cyphercircle", "#fef3c7")
        diagram_box(draw, (40, 400, 330, 590), "Flask web UI", "make web", "#fef3c7")
        property_box(draw, (430, 120, 830, 640), "Service layer", [
            "AuthService", "ProfileService", "GraphService", "SearchService",
            "StartupService", "VisualizationService", "", "validation and errors",
            "dataclass results",
        ], "#e0e7ff")
        diagram_box(draw, (930, 290, 1230, 470), "queries.py", "named, parameterized Cypher", "#e0e7ff")
        diagram_box(draw, (1330, 150, 1700, 380), "Database (db.py)", "only module importing the Neo4j driver; redacted QueryLog", "#fee2e2")
        diagram_box(draw, (1330, 470, 1700, 640), "Neo4j 5.26", "Community, Docker", "#dcfce7")
        diagram_box(draw, (930, 720, 1700, 880), "Data scripts", "download, preprocess, load, verify (SNAP ego-Twitter)", "#f1f5f9")
        diagram_arrow(draw, (330, 245), (430, 300))
        diagram_arrow(draw, (330, 495), (430, 450))
        diagram_arrow(draw, (830, 380), (930, 380))
        diagram_arrow(draw, (1230, 360), (1330, 290))
        diagram_arrow(draw, (1515, 380), (1515, 470))
        diagram_arrow(draw, (1515, 720), (1515, 640))

    def pipeline(draw: ImageDraw.ImageDraw) -> None:
        entries = [(40, "SNAP archive", "twitter.tar.gz"), (360, "Download", "checksum + extraction"), (680, "Preprocess", "select, clean, enrich"), (1000, "CSV outputs", "users, follows, circles"), (1320, "Loader", "batched UNWIND"), (1640, "Neo4j", "VERIFY_COUNTS")]
        for index, (x, title, body) in enumerate(entries):
            diagram_box(draw, (x, 240, x + 250, 500), title, body, "#e0f2fe" if index % 2 == 0 else "#ecfdf5")
            if index + 1 < len(entries):
                diagram_arrow(draw, (x + 250, 370), (entries[index + 1][0], 370))

    def use_cases(draw: ImageDraw.ImageDraw) -> None:
        diagram_box(draw, (70, 250, 350, 530), "User", "registration, login,\nsearch, exploration", "#fef3c7")
        diagram_box(draw, (520, 145, 900, 665), "Use cases", "UC-1 to UC-13\nCLI and web UI\nprofiles, follows\nsearch, recommendations\ndegrees of separation", "#e0e7ff")
        diagram_box(draw, (1080, 145, 1430, 665), "Extra", "VisualizationService\nego network\noffline HTML", "#dcfce7")
        diagram_box(draw, (1550, 250, 1840, 530), "Evidence", "QueryLog\nreport screenshots\nacceptance tests", "#fce7f3")
        diagram_arrow(draw, (350, 390), (520, 390))
        diagram_arrow(draw, (900, 390), (1080, 390))
        diagram_arrow(draw, (1430, 390), (1550, 390))

    save_diagram("schema", (1700, 980), schema)
    save_diagram("architecture", (1760, 930), architecture)
    save_diagram("pipeline", (1900, 680), pipeline)
    save_diagram("use_cases", (1900, 850), use_cases)


def inline(value: str) -> str:
    value = escape(value, {'"': "&quot;"})
    mark = re.escape(chr(96))
    value = re.sub(mark + r"([^" + mark + r"]+)" + mark, r'<font name="Courier" size="8.6">\1</font>', value)
    value = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", value)
    value = re.sub(r"\*([^*]+)\*", r"<i>\1</i>", value)
    return value


def small_caps(text: str, size: float) -> str:
    """Render text in small capitals, the IEEE style for section headings."""
    small = round(size * 0.78, 2)
    words = []
    for word in escape(text).split(" "):
        if re.fullmatch(r"[IVXLC]+\.|[A-Z]\.|&amp;", word) or not word:
            words.append(word)
        else:
            words.append(f'{word[0].upper()}<font size="{small}">{word[1:].upper()}</font>')
    return " ".join(words)


def roman(number: int) -> str:
    numerals = [(10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
    result = ""
    for value, symbol in numerals:
        while number >= value:
            result += symbol
            number -= value
    return result


def resolve_report_image(raw_path: str) -> Path:
    """Resolve a report image without allowing paths outside ``docs/report/``."""
    if REPORT.is_symlink():
        raise RuntimeError("symlink report directories are not allowed")
    relative = Path(raw_path)
    if relative.is_absolute():
        raise RuntimeError(f"report image path must be relative to docs/report/: {raw_path}")

    report_root = REPORT.resolve()
    candidate = REPORT / relative
    current = REPORT
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            raise RuntimeError(f"symlink report images are not allowed: {raw_path}")

    try:
        resolved = candidate.resolve(strict=False)
        resolved.relative_to(report_root)
    except ValueError as exc:
        raise RuntimeError(f"report image path escapes docs/report/: {raw_path}") from exc
    except OSError as exc:
        raise RuntimeError(f"required report image is missing: {candidate}") from exc

    if not resolved.is_file():
        raise RuntimeError(f"required report image is missing: {resolved}")
    return resolved


SERIF_CANDIDATES = {
    "Serif": ("/System/Library/Fonts/Supplemental/Times New Roman.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"),
    "Serif-Bold": ("/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"),
    "Serif-Italic": ("/System/Library/Fonts/Supplemental/Times New Roman Italic.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf"),
    "Serif-BoldItalic": ("/System/Library/Fonts/Supplemental/Times New Roman Bold Italic.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-BoldItalic.ttf"),
}
BUILTIN_SERIF = {"Serif": "Times-Roman", "Serif-Bold": "Times-Bold", "Serif-Italic": "Times-Italic", "Serif-BoldItalic": "Times-BoldItalic"}


@lru_cache(maxsize=None)
def serif_fonts() -> dict[str, str]:
    """Register a Unicode Times-style family, falling back to the built-in Times."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.fonts import addMapping

    names: dict[str, str] = {}
    for name, candidates in SERIF_CANDIDATES.items():
        path = next((Path(candidate) for candidate in candidates if Path(candidate).is_file()), None)
        if path is None:
            return dict(BUILTIN_SERIF)
        pdfmetrics.registerFont(TTFont(f"CC{name}", str(path)))
        names[name] = f"CC{name}"
    addMapping(names["Serif"], 0, 0, names["Serif"])
    addMapping(names["Serif"], 1, 0, names["Serif-Bold"])
    addMapping(names["Serif"], 0, 1, names["Serif-Italic"])
    addMapping(names["Serif"], 1, 1, names["Serif-BoldItalic"])
    return names


TEXT_WIDTH = 6.5 * inch


def report_styles() -> Any:
    fonts = serif_fonts()
    ink = colors.HexColor("#000000")
    result = getSampleStyleSheet()
    base = dict(fontName=fonts["Serif"], textColor=ink)
    result.add(ParagraphStyle("ReportTitle", parent=result["Title"], fontName=fonts["Serif"], fontSize=24, leading=29, textColor=ink, alignment=TA_CENTER, spaceAfter=14))
    result.add(ParagraphStyle("Author", parent=result["BodyText"], **base, fontSize=10.5, leading=13, alignment=TA_CENTER))
    result.add(ParagraphStyle("Abstract", parent=result["BodyText"], fontName=fonts["Serif-Bold"], textColor=ink, fontSize=9.6, leading=11.8, alignment=TA_JUSTIFY, firstLineIndent=12, spaceBefore=10, spaceAfter=8))
    result.add(ParagraphStyle("H2Report", parent=result["Heading2"], **base, fontSize=11, leading=14, alignment=TA_CENTER, spaceBefore=14, spaceAfter=6, keepWithNext=True))
    result.add(ParagraphStyle("H3Report", parent=result["Heading3"], fontName=fonts["Serif-Italic"], textColor=ink, fontSize=10.5, leading=13, spaceBefore=8, spaceAfter=4, keepWithNext=True))
    result.add(ParagraphStyle("BodyReport", parent=result["BodyText"], **base, fontSize=10.5, leading=13.2, alignment=TA_JUSTIFY, firstLineIndent=12, spaceAfter=3))
    result.add(ParagraphStyle("ListReport", parent=result["BodyText"], **base, fontSize=10.5, leading=13.2, alignment=TA_JUSTIFY))
    result.add(ParagraphStyle("CellReport", parent=result["BodyText"], **base, fontSize=8.8, leading=10.6))
    result.add(ParagraphStyle("CodeReport", parent=result["Code"], fontName="Courier", fontSize=7.9, leading=9.4, leftIndent=16, textColor=ink, spaceBefore=4, spaceAfter=7))
    result.add(ParagraphStyle("Caption", parent=result["BodyText"], **base, fontSize=8.6, leading=10.4, alignment=TA_JUSTIFY, spaceBefore=4, spaceAfter=10))
    result.add(ParagraphStyle("TableCaption", parent=result["BodyText"], **base, fontSize=8.6, leading=10.4, alignment=TA_CENTER, spaceBefore=8, spaceAfter=0, keepWithNext=True))
    result.add(ParagraphStyle("Reference", parent=result["BodyText"], **base, fontSize=8.8, leading=10.6, leftIndent=20, firstLineIndent=-20, spaceAfter=2))
    return result


def parse_table(lines: list[str], style: Any, caption: str | None = None, number: int = 0) -> list[Any]:
    """Render a Markdown table with IEEE-style horizontal rules and an optional caption above it."""
    rows = []
    for line in lines:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if all(set(cell) <= {"-", ":", " "} for cell in cells):
            continue
        rows.append([Paragraph(inline(cell), style["CellReport"]) for cell in cells])
    columns = max(len(row) for row in rows)
    # Approximate glyph widths in points: Courier is 0.6 em, the serif about 0.5 em.
    code_pt, text_pt, padding = 0.6 * 8.6, 0.5 * 8.8, 10

    def cell_points(cell: str) -> float:
        code = sum(len(part) for part in re.findall(r"`([^`]*)`", cell))
        return len(re.sub(r"`[^`]*`|\*", "", cell)) * text_pt + code * code_pt + padding

    def longest_word_points(cell: str) -> float:
        words = re.findall(r"`[^`]*`|\S+", cell)
        return max((len(word.strip("`")) * (code_pt if word.startswith("`") else text_pt) for word in words), default=0) + padding

    body_lines = [line for line in lines if not set(line.strip()) <= {"|", "-", ":", " "}]
    split = [line.strip().strip("|").split("|") for line in body_lines]
    natural = [max(cell_points(row[index]) if index < len(row) else padding for row in split) for index in range(columns)]
    minimum = [max(longest_word_points(row[index]) if index < len(row) else padding for row in split) for index in range(columns)]
    if sum(natural) <= TEXT_WIDTH:
        # Everything fits on one line: share the spare width evenly.
        spare = (TEXT_WIDTH - sum(natural)) / columns
        widths = [width + spare for width in natural]
    elif sum(minimum) >= TEXT_WIDTH:
        widths = [TEXT_WIDTH * width / sum(minimum) for width in minimum]
    else:
        # Give every column room for its longest word, then share the rest by need.
        extra = [max(width - floor, 0) for width, floor in zip(natural, minimum)]
        spare = TEXT_WIDTH - sum(minimum)
        widths = [floor + spare * need / sum(extra) for floor, need in zip(minimum, extra)]
    table = Table(rows, colWidths=widths, repeatRows=1, hAlign="CENTER")
    table.setStyle(TableStyle([
        ("LINEABOVE", (0, 0), (-1, 0), 0.9, colors.black),
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.black),
        ("LINEBELOW", (0, -1), (-1, -1), 0.9, colors.black),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    parts: list[Any] = []
    if caption:
        parts.append(Paragraph(f"TABLE {roman(number)}", style["TableCaption"]))
        parts.append(Paragraph(small_caps(caption, 8.6), style["TableCaption"]))
        parts.append(Spacer(1, 4))
    parts.append(table)
    # Keep a caption on the same page as its table.
    return [KeepTogether(parts), Spacer(1, 8)]


def author_block(lines: list[str], style: Any) -> Table:
    cells = []
    for line in lines:
        name, student_id, email = [part.strip() for part in line.split("|")]
        cells.append([
            Paragraph(f'<font size="12">{escape(name)}</font>', style["Author"]),
            Paragraph(escape(student_id), style["Author"]),
            Paragraph(escape(email), style["Author"]),
        ])
    table = Table([cells], colWidths=[TEXT_WIDTH / len(cells)] * len(cells), hAlign="CENTER")
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return table


def report_flowables(markdown: str, style: Any) -> list[Any]:
    lines = markdown.splitlines()
    result: list[Any] = []
    paragraph: list[str] = []
    fence = chr(96) * 3
    index = 0
    figure_number = 0
    table_number = 0
    pending_caption: str | None = None

    def flush() -> None:
        if paragraph:
            text = " ".join(part.strip() for part in paragraph)
            if text:
                result.append(Paragraph(inline(text), style["BodyReport"]))
            paragraph.clear()

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped == "<!-- PAGEBREAK -->":
            flush()
            result.append(PageBreak())
            index += 1
        elif stripped in {"::: authors", "::: abstract", "::: center"}:
            flush()
            block = []
            index += 1
            while index < len(lines) and lines[index].strip() != ":::":
                if lines[index].strip():
                    block.append(lines[index].strip())
                index += 1
            if index >= len(lines):
                raise RuntimeError(f"unterminated report block: {stripped}")
            index += 1
            if stripped == "::: authors":
                result.extend([author_block(block, style), Spacer(1, 6)])
            elif stripped == "::: center":
                result.extend(Paragraph(inline(item), style["Author"]) for item in block)
            else:
                result.append(Paragraph("<i>Abstract</i>\u2014" + inline(" ".join(block)), style["Abstract"]))
        elif not stripped:
            flush()
            index += 1
        elif line.startswith(fence):
            flush()
            code = []
            index += 1
            while index < len(lines) and not lines[index].startswith(fence):
                code.append(lines[index])
                index += 1
            if index >= len(lines):
                raise RuntimeError("unterminated report code block")
            result.append(Preformatted("\n".join(code), style["CodeReport"]))
            index += 1
        elif line.startswith("![") and line.endswith(")"):
            flush()
            match = re.fullmatch(r"!\[([^]]*)\]\(([^)]+)\)", stripped)
            if not match:
                raise RuntimeError(f"invalid report image syntax: {line}")
            alt, raw_path = match.groups()
            image_path = resolve_report_image(raw_path)
            with Image.open(image_path) as image:
                width, height = image.size
            scale = min(TEXT_WIDTH / width, (4.6 * inch) / height, 1)
            figure_number += 1
            # Keep each figure and its caption on the same page.
            result.append(KeepTogether([
                Spacer(1, 4),
                PdfImage(str(image_path), width=width * scale, height=height * scale),
                Paragraph(f"Fig. {figure_number}.&nbsp;&nbsp;" + inline(alt), style["Caption"]),
            ]))
            index += 1
        elif line.startswith("Table: "):
            flush()
            pending_caption = stripped[len("Table: "):]
            index += 1
        elif line.startswith("# "):
            flush()
            result.append(Paragraph(inline(line[2:]), style["ReportTitle"]))
            index += 1
        elif line.startswith("## "):
            flush()
            result.append(Paragraph(small_caps(line[3:], 11), style["H2Report"]))
            index += 1
        elif line.startswith("### "):
            flush()
            result.append(Paragraph(inline(line[4:]), style["H3Report"]))
            index += 1
        elif line.startswith("|"):
            flush()
            table_lines = []
            while index < len(lines) and lines[index].startswith("|"):
                table_lines.append(lines[index])
                index += 1
            if pending_caption:
                table_number += 1
            result.extend(parse_table(table_lines, style, pending_caption, table_number))
            pending_caption = None
        elif re.match(r"^\[\d+\] ", line):
            flush()
            result.append(Paragraph(inline(stripped), style["Reference"]))
            index += 1
        elif line.startswith("- ") or line.startswith("* "):
            flush()
            items = []
            while index < len(lines) and (lines[index].startswith("- ") or lines[index].startswith("* ")):
                items.append(ListItem(Paragraph(inline(lines[index][2:]), style["ListReport"]), leftIndent=24))
                index += 1
            result.extend([ListFlowable(items, bulletType="bullet", start="\u2022", leftIndent=24, bulletFontName=serif_fonts()["Serif"], bulletFontSize=9), Spacer(1, 4)])
        else:
            paragraph.append(line)
            index += 1
    flush()
    # A heading must not be left alone at the bottom of a page: join it to a
    # following table or figure group, which is otherwise moved as one block.
    joined: list[Any] = []
    for flowable in result:
        if isinstance(flowable, KeepTogether):
            headings: list[Any] = []
            while joined and isinstance(joined[-1], Paragraph) and getattr(joined[-1].style, "keepWithNext", False):
                headings.insert(0, joined.pop())
            if headings:
                flowable = KeepTogether([*headings, *flowable._content])
        joined.append(flowable)
    return joined


def page_decor(canvas: Any, document: Any) -> None:
    canvas.saveState()
    width, _ = letter
    canvas.setFont(serif_fonts()["Serif"], 9)
    canvas.drawCentredString(width / 2, 0.5 * inch, str(document.page))
    canvas.restoreState()


def build_pdf() -> None:
    document = BaseDocTemplate(
        str(PDF), pagesize=letter, rightMargin=1.0 * inch, leftMargin=1.0 * inch,
        topMargin=0.85 * inch, bottomMargin=0.85 * inch,
        title="Cypher Circle: A Social Network on a Neo4j Property Graph",
        author="Tejas Chakkarwar, Daniel Nguyen, Thanh Trung Nguyen",
    )
    frame = Frame(document.leftMargin, document.bottomMargin, document.width, document.height, id="normal")
    document.addPageTemplates([PageTemplate(id="report", frames=[frame], onPage=page_decor)])

    def deterministic_canvas(filename: str, **kwargs: Any) -> Canvas:
        # ReportLab otherwise writes the current time into CreationDate and
        # ModDate, making an unchanged report produce a different archive.
        kwargs["invariant"] = 1
        return Canvas(filename, **kwargs)

    document.build(
        report_flowables(MARKDOWN.read_text(encoding="utf-8"), report_styles()),
        canvasmaker=deterministic_canvas,
    )


def main() -> int:
    data = load_log()
    tests = unit_result()
    counts, live_note = live_counts()
    build_diagrams()
    MARKDOWN.write_text(render(data, tests, counts, live_note), encoding="utf-8")
    build_pdf()
    print(f"Built {PDF}")
    print(f"Processed counts: users={data['users']} follows={data['edges_final']} circles={data['circles']} memberships={data['memberships']}")
    print(live_note)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ImportError, OSError, RuntimeError, TypeError, ValueError) as exc:
        print(f"report build failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
