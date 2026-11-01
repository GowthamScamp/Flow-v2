def render_text(rows):
    lines = []
    for row in rows:
        lines.append(f"{row.name}: {row.total}")
    return "\n".join(lines)


def render_csv(rows):
    lines = ["name,total"]
    for row in rows:
        lines.append(f"{row.name},{row.total}")
    return "\n".join(lines)
