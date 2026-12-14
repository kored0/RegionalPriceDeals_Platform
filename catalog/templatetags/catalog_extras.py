"""Template filters for price formatting."""
from django import template

register = template.Library()


@register.filter
def som(value):
    """Format integer amount with spaces as thousands separator."""
    if value is None or value == "":
        return "—"
    try:
        return f"{int(value):,}".replace(",", " ")
    except (TypeError, ValueError):
        return value
