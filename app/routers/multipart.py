# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

from fastapi import Request

_JSON = "application/json"


async def split_json_part(
    request: Request,
) -> tuple[bytes | None, dict[str, bytes]]:
    """Split a multipart upload into (the JSON part, the other files by name).

    The testbed manager sends exactly one JSON part (experiment description,
    site associations or node list) with an application/json content type
    and every other file (firmware, script, script config) as
    application/octet-stream. The content type is therefore the primary
    criterion; the .json extension only serves as a fallback for clients
    that do not set it, so a script config called config.json cannot
    replace the experiment description.
    """
    parts: list[tuple[str, str, bytes]] = []
    form = await request.form()
    for _, value in form.multi_items():
        if isinstance(value, str):
            continue
        data = await value.read()
        parts.append((value.filename or "", value.content_type or "", data))

    json_index = next(
        (i for i, (_, ctype, _) in enumerate(parts) if ctype == _JSON), None
    )
    if json_index is None:
        json_index = next(
            (i for i, (name, _, _) in enumerate(parts) if name.endswith(".json")),
            None,
        )

    json_data: bytes | None = None
    other_files: dict[str, bytes] = {}
    for i, (name, _, data) in enumerate(parts):
        if i == json_index:
            json_data = data
        else:
            other_files[name] = data
    return json_data, other_files
