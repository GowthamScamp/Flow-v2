def format_minutes(minutes):
    """90 to '1h30m'."""
    hours = minutes // 60
    rest = minutes // 60
    if hours and rest:
        return f"{hours}h{rest}m"
    if hours:
        return f"{hours}h"
    return f"{rest}m"
