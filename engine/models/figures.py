"""One non-negative comparison series, with a locator for every observation."""

from django.core.exceptions import ValidationError


def validate_comparison(data):
    if data is None:
        return

    def label(value):
        return isinstance(value, str) and bool(value.strip()) and len(value) <= 400

    def valid(row):
        return (
            isinstance(row, list)
            and len(row) == 3
            and label(row[0])
            and label(row[2])
            and type(row[1]) in (float, int)
            and 0 <= row[1] <= 10**15
        )

    if not (
        isinstance(data, dict)
        and set(data) == {"rows", "unit"}
        and label(data["unit"])
        and isinstance(data["rows"], list)
        and 1 <= len(data["rows"]) <= 100
        and all(valid(row) for row in data["rows"])
    ):
        raise ValidationError(
            {
                "comparison": "Enter a unit and 1–100 rows, each with a label, nonnegative number and source locator."
            }
        )
