import re

import nh3
from django import template
from django.utils.safestring import mark_safe

register = template.Library()

# What the summary editor can produce, plus lists and links from pasted text
ALLOWED_TAGS = {
    "a", "b", "br", "em", "h2", "h3", "h4", "i", "li", "ol", "p", "strong",
    "u", "ul",
}
ALLOWED_ATTRIBUTES = {"a": {"href"}}
ALLOWED_URL_SCHEMES = {"http", "https", "mailto"}


@register.filter
def clean_html(value):
    """
    Renders rich text from the editor, removing scripts, event handlers and
    any other markup that is not on the allowlist.

    Usage in template:
    {{ cv.summary|clean_html }}
    """
    if not value:
        return ""
    return mark_safe(nh3.clean(
        value,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes=ALLOWED_URL_SCHEMES,
    ))


@register.filter
def clean_url(value):
    """
    Removes 'http://', 'https://', 'http://www.', and 'https://www.' from the beginning of a string.

    Usage in template:
    {{ url_string|clean_url }}
    """
    pattern = r"^(https?://)?(www\.)?"
    return re.sub(pattern, "", value)
