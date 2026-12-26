from typing import Any, cast

from web.app import templates


def load_macro(*, template_name: str, attribute_name: str) -> Any:
    # Jinja compiles macros onto a dynamically built module object, so the
    # attribute is invisible to static analysis; isolate the cast here.
    module = templates.get_template(template_name).module
    return getattr(cast(Any, module), attribute_name)
