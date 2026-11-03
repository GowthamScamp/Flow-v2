def parse(text):
    """'1h30m' to minutes."""
    total = 0
    number = ""
    for character in text:
        if character.isdigit():
            number += character
        elif character == "h":
            total += int(number) * 60
            number = ""
        elif character == "m":
            total += int(number) * 60
            number = ""
    return total
