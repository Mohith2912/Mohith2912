import html
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


COLORS = {
    0: "#EBE4D8",
    1: "#F0C5BD",
    2: "#D46E62",
    3: "#A51E18",
    4: "#171414",
}


def parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def load_from_json(path: Path) -> dict[date, tuple[int, int]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    contributions: dict[date, tuple[int, int]] = {}
    for item in data["contributions"]:
        day = parse_date(item["date"])
        count = int(item["count"])
        raw_level = item.get("level", item.get("intensity", 0))
        level = max(0, min(4, int(raw_level)))
        contributions[day] = (count, level)
    return contributions


def load_from_github_html(path: Path) -> dict[date, tuple[int, int]]:
    text = path.read_text(encoding="utf-8")
    contributions: dict[date, tuple[int, int]] = {}

    tooltip_counts: dict[str, int] = {}
    for match in re.finditer(
        r'id="([^"]+)"[^>]*>.*?<tool-tip[^>]*for="\1"[^>]*>\s*([^<]+?)\s*</tool-tip>',
        text,
        re.DOTALL,
    ):
        cell_id, tip = match.groups()
        if tip.lower().startswith("no contribution"):
            tooltip_counts[cell_id] = 0
        else:
            num = re.match(r"([\d,]+)\s+contribution", tip)
            if num:
                tooltip_counts[cell_id] = int(num.group(1).replace(",", ""))

    for match in re.finditer(
        r"<td\b[^>]*>",
        text,
    ):
        tag = match.group(0)
        date_m = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', tag)
        level_m = re.search(r'data-level="([0-4])"', tag)
        if not date_m or not level_m:
            continue
        id_m = re.search(r'id="([^"]+)"', tag)
        count = tooltip_counts.get(id_m.group(1), 0) if id_m else 0
        contributions[parse_date(date_m.group(1))] = (count, int(level_m.group(1)))

    if not contributions:
        raise ValueError("No contribution cells found in GitHub HTML response.")
    return contributions


def load_contributions(path: Path) -> dict[date, tuple[int, int]]:
    content = path.read_text(encoding="utf-8").lstrip()
    if content.startswith("{"):
        return load_from_json(path)
    return load_from_github_html(path)


def fallback_level(count: int, maximum: int) -> int:
    if count <= 0:
        return 0
    if count >= maximum:
        return 4
    ratio = count / maximum
    if ratio >= 0.66:
        return 3
    if ratio >= 0.33:
        return 2
    return 1


def build_svg(contributions: dict[date, tuple[int, int]]) -> str:
    today = datetime.now(timezone.utc).date()
    eligible_days = [day for day in contributions if day <= today]
    if not eligible_days:
        raise ValueError("No contribution dates on or before today found.")

    latest = max(eligible_days)
    start = latest - timedelta(days=364)
    start -= timedelta(days=(start.weekday() + 1) % 7)  # align to Sunday

    rect_size = 12
    rect_gap = 3
    step = rect_size + rect_gap
    left = 30
    top = 18
    weeks = ((latest - start).days // 7) + 1
    width = left + weeks * step - rect_gap + 4
    height = top + 7 * step - rect_gap + 2

    positive_counts = [count for count, _ in contributions.values() if count > 0]
    has_levels = any(lvl > 0 for _, lvl in contributions.values())
    maximum = max(positive_counts) if positive_counts else 1

    svg = [
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg">',
        '<rect width="100%" height="100%" rx="10" fill="#FAF7F2" stroke="#9E1F1C" stroke-opacity="0.32" stroke-width="1.4"/>',
        "<style>"
        '.month-label{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-size:11px;fill:#4F4742}'
        '.day-label{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-size:11px;fill:#4F4742}'
        "</style>",
        f'<g transform="translate({left},{top})">',
        '<text x="-6" y="21" text-anchor="end" class="day-label" dominant-baseline="middle">Mon</text>',
        '<text x="-6" y="51" text-anchor="end" class="day-label" dominant-baseline="middle">Wed</text>',
        '<text x="-6" y="81" text-anchor="end" class="day-label" dominant-baseline="middle">Fri</text>',
    ]

    month_labels: list[tuple[int, str]] = []
    prev_month: tuple[int, int] | None = None
    for week in range(weeks):
        week_start = start + timedelta(days=week * 7)
        month_key = (week_start.year, week_start.month)
        if week_start <= latest and month_key != prev_month:
            if not month_labels or week - month_labels[-1][0] >= 2:
                month_labels.append((week, week_start.strftime("%b")))
            prev_month = month_key

        for weekday in range(7):
            day = week_start + timedelta(days=weekday)
            if day > latest:
                continue
            count, lvl = contributions.get(day, (0, 0))
            color_level = lvl if has_levels else fallback_level(count, maximum)
            x = week * step
            y = weekday * step
            noun = "contribution" if count == 1 else "contributions"
            title = html.escape(f"{day.isoformat()}: {count} {noun}")
            svg.append(
                f'<rect x="{x}" y="{y}" width="{rect_size}" height="{rect_size}" '
                f'fill="{COLORS[color_level]}" rx="2" ry="2">'
                f"<title>{title}</title></rect>"
            )

    for week, label in month_labels:
        x = week * step
        svg.append(
            f'<text x="{x}" y="-5" text-anchor="start" class="month-label">{label}</text>'
        )

    svg.append("</g>")
    svg.append("</svg>\n")
    return "".join(svg)


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("Usage: generate_contribution_heatmap.py <input-file> <svg-file>")

    contributions = load_contributions(Path(sys.argv[1]))
    svg_content = build_svg(contributions)
    out_path = Path(sys.argv[2])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(svg_content, encoding="utf-8")


if __name__ == "__main__":
    main()
