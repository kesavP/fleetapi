from http import HTTPStatus
from io import BytesIO
from typing import Any
from urllib.parse import quote

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.error import Error
from ...models.export_spans_format import ExportSpansFormat
from ...models.export_spans_status import ExportSpansStatus
from ...types import UNSET, File, Response, Unset


def _get_kwargs(
    project: str,
    *,
    from_: str,
    to: str | Unset = UNSET,
    service: str | Unset = UNSET,
    name: str | Unset = UNSET,
    status: ExportSpansStatus | Unset = UNSET,
    root: bool | Unset = UNSET,
    format_: ExportSpansFormat | Unset = ExportSpansFormat.ARROW,
) -> dict[str, Any]:

    params: dict[str, Any] = {}

    params["from"] = from_

    params["to"] = to

    params["service"] = service

    params["name"] = name

    json_status: str | Unset = UNSET
    if not isinstance(status, Unset):
        json_status = status.value

    params["status"] = json_status

    params["root"] = root

    json_format_: str | Unset = UNSET
    if not isinstance(format_, Unset):
        json_format_ = format_.value

    params["format"] = json_format_

    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/projects/{project}/export/spans".format(
            project=quote(str(project), safe=""),
        ),
        "params": params,
    }

    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Error | File | None:
    if response.status_code == 200:
        response_200 = File(payload=BytesIO(response.content))

        return response_200

    if response.status_code == 400:
        response_400 = Error.from_dict(response.json())

        return response_400

    if response.status_code == 401:
        response_401 = Error.from_dict(response.json())

        return response_401

    if response.status_code == 403:
        response_403 = Error.from_dict(response.json())

        return response_403

    if response.status_code == 404:
        response_404 = Error.from_dict(response.json())

        return response_404

    if response.status_code == 413:
        response_413 = Error.from_dict(response.json())

        return response_413

    if response.status_code == 429:
        response_429 = Error.from_dict(response.json())

        return response_429

    if response.status_code == 502:
        response_502 = Error.from_dict(response.json())

        return response_502

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Response[Error | File]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    from_: str,
    to: str | Unset = UNSET,
    service: str | Unset = UNSET,
    name: str | Unset = UNSET,
    status: ExportSpansStatus | Unset = UNSET,
    root: bool | Unset = UNSET,
    format_: ExportSpansFormat | Unset = ExportSpansFormat.ARROW,
) -> Response[Error | File]:
    """Export spans for a time range, streamed.

    Args:
        project (str):
        from_ (str):
        to (str | Unset):
        service (str | Unset):
        name (str | Unset):
        status (ExportSpansStatus | Unset):
        root (bool | Unset):
        format_ (ExportSpansFormat | Unset):  Default: ExportSpansFormat.ARROW.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Error | File]
    """

    kwargs = _get_kwargs(
        project=project,
        from_=from_,
        to=to,
        service=service,
        name=name,
        status=status,
        root=root,
        format_=format_,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    from_: str,
    to: str | Unset = UNSET,
    service: str | Unset = UNSET,
    name: str | Unset = UNSET,
    status: ExportSpansStatus | Unset = UNSET,
    root: bool | Unset = UNSET,
    format_: ExportSpansFormat | Unset = ExportSpansFormat.ARROW,
) -> Error | File | None:
    """Export spans for a time range, streamed.

    Args:
        project (str):
        from_ (str):
        to (str | Unset):
        service (str | Unset):
        name (str | Unset):
        status (ExportSpansStatus | Unset):
        root (bool | Unset):
        format_ (ExportSpansFormat | Unset):  Default: ExportSpansFormat.ARROW.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Error | File
    """

    return sync_detailed(
        project=project,
        client=client,
        from_=from_,
        to=to,
        service=service,
        name=name,
        status=status,
        root=root,
        format_=format_,
    ).parsed


async def asyncio_detailed(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    from_: str,
    to: str | Unset = UNSET,
    service: str | Unset = UNSET,
    name: str | Unset = UNSET,
    status: ExportSpansStatus | Unset = UNSET,
    root: bool | Unset = UNSET,
    format_: ExportSpansFormat | Unset = ExportSpansFormat.ARROW,
) -> Response[Error | File]:
    """Export spans for a time range, streamed.

    Args:
        project (str):
        from_ (str):
        to (str | Unset):
        service (str | Unset):
        name (str | Unset):
        status (ExportSpansStatus | Unset):
        root (bool | Unset):
        format_ (ExportSpansFormat | Unset):  Default: ExportSpansFormat.ARROW.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Error | File]
    """

    kwargs = _get_kwargs(
        project=project,
        from_=from_,
        to=to,
        service=service,
        name=name,
        status=status,
        root=root,
        format_=format_,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    from_: str,
    to: str | Unset = UNSET,
    service: str | Unset = UNSET,
    name: str | Unset = UNSET,
    status: ExportSpansStatus | Unset = UNSET,
    root: bool | Unset = UNSET,
    format_: ExportSpansFormat | Unset = ExportSpansFormat.ARROW,
) -> Error | File | None:
    """Export spans for a time range, streamed.

    Args:
        project (str):
        from_ (str):
        to (str | Unset):
        service (str | Unset):
        name (str | Unset):
        status (ExportSpansStatus | Unset):
        root (bool | Unset):
        format_ (ExportSpansFormat | Unset):  Default: ExportSpansFormat.ARROW.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Error | File
    """

    return (
        await asyncio_detailed(
            project=project,
            client=client,
            from_=from_,
            to=to,
            service=service,
            name=name,
            status=status,
            root=root,
            format_=format_,
        )
    ).parsed
