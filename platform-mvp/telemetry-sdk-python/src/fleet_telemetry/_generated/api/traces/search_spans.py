from http import HTTPStatus
from typing import Any
from urllib.parse import quote

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.error import Error
from ...models.search_spans_status import SearchSpansStatus
from ...models.spans_response import SpansResponse
from ...types import UNSET, Response, Unset


def _get_kwargs(
    project: str,
    *,
    service: str | Unset = UNSET,
    name: str | Unset = UNSET,
    status: SearchSpansStatus | Unset = UNSET,
    min_duration_ms: int | Unset = UNSET,
    root: bool | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    limit: int | Unset = 100,
) -> dict[str, Any]:

    params: dict[str, Any] = {}

    params["service"] = service

    params["name"] = name

    json_status: str | Unset = UNSET
    if not isinstance(status, Unset):
        json_status = status.value

    params["status"] = json_status

    params["min_duration_ms"] = min_duration_ms

    params["root"] = root

    params["from"] = from_

    params["to"] = to

    params["limit"] = limit

    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/projects/{project}/traces".format(
            project=quote(str(project), safe=""),
        ),
        "params": params,
    }

    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Error | SpansResponse | None:
    if response.status_code == 200:
        response_200 = SpansResponse.from_dict(response.json())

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

    if response.status_code == 500:
        response_500 = Error.from_dict(response.json())

        return response_500

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Response[Error | SpansResponse]:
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
    service: str | Unset = UNSET,
    name: str | Unset = UNSET,
    status: SearchSpansStatus | Unset = UNSET,
    min_duration_ms: int | Unset = UNSET,
    root: bool | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    limit: int | Unset = 100,
) -> Response[Error | SpansResponse]:
    """Search spans, newest first.

    Args:
        project (str):
        service (str | Unset):
        name (str | Unset):
        status (SearchSpansStatus | Unset):
        min_duration_ms (int | Unset):
        root (bool | Unset):
        from_ (str | Unset):
        to (str | Unset):
        limit (int | Unset):  Default: 100.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Error | SpansResponse]
    """

    kwargs = _get_kwargs(
        project=project,
        service=service,
        name=name,
        status=status,
        min_duration_ms=min_duration_ms,
        root=root,
        from_=from_,
        to=to,
        limit=limit,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    service: str | Unset = UNSET,
    name: str | Unset = UNSET,
    status: SearchSpansStatus | Unset = UNSET,
    min_duration_ms: int | Unset = UNSET,
    root: bool | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    limit: int | Unset = 100,
) -> Error | SpansResponse | None:
    """Search spans, newest first.

    Args:
        project (str):
        service (str | Unset):
        name (str | Unset):
        status (SearchSpansStatus | Unset):
        min_duration_ms (int | Unset):
        root (bool | Unset):
        from_ (str | Unset):
        to (str | Unset):
        limit (int | Unset):  Default: 100.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Error | SpansResponse
    """

    return sync_detailed(
        project=project,
        client=client,
        service=service,
        name=name,
        status=status,
        min_duration_ms=min_duration_ms,
        root=root,
        from_=from_,
        to=to,
        limit=limit,
    ).parsed


async def asyncio_detailed(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    service: str | Unset = UNSET,
    name: str | Unset = UNSET,
    status: SearchSpansStatus | Unset = UNSET,
    min_duration_ms: int | Unset = UNSET,
    root: bool | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    limit: int | Unset = 100,
) -> Response[Error | SpansResponse]:
    """Search spans, newest first.

    Args:
        project (str):
        service (str | Unset):
        name (str | Unset):
        status (SearchSpansStatus | Unset):
        min_duration_ms (int | Unset):
        root (bool | Unset):
        from_ (str | Unset):
        to (str | Unset):
        limit (int | Unset):  Default: 100.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Error | SpansResponse]
    """

    kwargs = _get_kwargs(
        project=project,
        service=service,
        name=name,
        status=status,
        min_duration_ms=min_duration_ms,
        root=root,
        from_=from_,
        to=to,
        limit=limit,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    service: str | Unset = UNSET,
    name: str | Unset = UNSET,
    status: SearchSpansStatus | Unset = UNSET,
    min_duration_ms: int | Unset = UNSET,
    root: bool | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    limit: int | Unset = 100,
) -> Error | SpansResponse | None:
    """Search spans, newest first.

    Args:
        project (str):
        service (str | Unset):
        name (str | Unset):
        status (SearchSpansStatus | Unset):
        min_duration_ms (int | Unset):
        root (bool | Unset):
        from_ (str | Unset):
        to (str | Unset):
        limit (int | Unset):  Default: 100.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Error | SpansResponse
    """

    return (
        await asyncio_detailed(
            project=project,
            client=client,
            service=service,
            name=name,
            status=status,
            min_duration_ms=min_duration_ms,
            root=root,
            from_=from_,
            to=to,
            limit=limit,
        )
    ).parsed
