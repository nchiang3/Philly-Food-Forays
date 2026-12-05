"""Check-before-you-go notes: hours, accessibility, and food allergies.

The app can't confirm a stop's current hours, its accessibility, or how it
handles food allergies, so these notes say so and point people to better
sources. In the app they sit behind a small warning icon that opens on
hover or focus (like Streamlit's "?" help icons), so they don't clutter the
page; exports carry the same words as plain text.
"""

from __future__ import annotations

from html import escape

DISABILITY_OFFICE_URL = "https://www.phila.gov/departments/office-for-people-with-disabilities/"
DISABILITY_OFFICE_NAME = "Philadelphia Office for People with Disabilities"

HOURS_NOTE = "Hours change, so check Google Maps for each stop's current hours before you go."
ACCESS_NOTE = (
    "We're sorry, but we can't confirm accessibility or food-allergy information "
    "at this time, and we recognize this is a limitation. Check outside reviews, "
    "call the business, or reach out to a local disability representative or "
    "organization, such as the"
)
RESTROOM_NOTE = (
    "Restroom listings come from community maps and may be out of date or "
    "closed to the public. We can't confirm whether they're accessible."
)


def plain_note() -> str:
    """The full note as plain text, for PDF, Word, calendar, and email."""
    return f"Check before you go: {HOURS_NOTE} {ACCESS_NOTE} {DISABILITY_OFFICE_NAME} ({DISABILITY_OFFICE_URL})."


def _body(extra: str | None = None) -> str:
    parts = []
    if extra:
        parts.append(f"<span class='care-tip-line'>{escape(extra)}</span>")
    parts.append(f"<span class='care-tip-line'>{escape(HOURS_NOTE)}</span>")
    parts.append(
        f"<span class='care-tip-line'>{escape(ACCESS_NOTE)} "
        f'<a href="{DISABILITY_OFFICE_URL}" target="_blank" rel="noopener">'
        f"{escape(DISABILITY_OFFICE_NAME)}</a>.</span>"
    )
    return "".join(parts)


def tip_html(
    extra: str | None = None, label: str = "Check before you go", align: str = "center"
) -> str:
    """A small warning icon that shows the note on hover or keyboard focus.

    ``extra`` adds a sentence for the place it's shown, such as restrooms.
    ``align`` is ``"center"``, ``"start"`` or ``"end"`` (which side the popup
    lines up with), plus ``"up"`` to open it above the icon, for icons right
    above a map, which would otherwise cover it.
    """
    return (
        f'<span class="care-tip {" ".join("care-tip-" + part for part in align.split())}" '
        f'tabindex="0" role="button" aria-label="{escape(label)}">'
        '<span class="care-tip-icon" aria-hidden="true">⚠</span>'
        f'<span class="care-tip-body" role="tooltip"><strong>{escape(label)}</strong>'
        f"{_body(extra)}</span></span>"
    )


def short_note() -> str:
    """A shorter version for space-limited places, such as email links."""
    return (
        "Check before you go: confirm hours on Google Maps. We can't confirm "
        f"accessibility or food allergies; call ahead or see {DISABILITY_OFFICE_URL}"
    )
