from collections.abc import Sequence
from typing import Any

from django import template

from krm3.utils import numbers

register = template.Library()


@register.filter
def at(sequence: Sequence[Any], index: int) -> Any:
    return sequence[index]


@register.filter
def is_negative(value: object) -> bool:
    return str(value).startswith('-')


@register.filter
def normal(value: object) -> str:
    return numbers.normal(value)
