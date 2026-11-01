def render_text(rows):
    lines = []
    for row in rows:
        lines.append(f"{row.name}: {row.total}")
    return "\n".join(lines)
