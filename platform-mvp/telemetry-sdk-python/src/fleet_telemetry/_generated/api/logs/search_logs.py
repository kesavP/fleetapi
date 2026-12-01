from http import HTTPStatus
from typing import Any
from urllib.parse import quote

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.error import Error
from ...models.logs_response import LogsResponse
from ...types import UNSET, Response, Unset


def _get_kwargs(
    project: str,
    *,
    service: str | Unset = UNSET,
    severity: str | Unset = UNSET,
    q: str | Unset = UNSET,
    trace_id: str | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    limit: int | Unset = 100,
) -> dict[str, Any]:

    params: dict[str, Any] = {}

    params["service"] = service

    params["severity"] = severity

    params["q"] = q

    params["trace_id"] = trace_id

    params["from"] = from_

    params["to"] = to

    params["limit"] = limit

    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/projects/{project}/logs".format(
            project=quote(str(project), safe=""),
        ),
        "params": params,
    }

    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Error | LogsResponse | None:
    if response.status_code == 200:
        response_200 = LogsResponse.from_dict(response.json())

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
) -> Response[Error | LogsResponse]:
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
    severity: str | Unset = UNSET,
    q: str | Unset = UNSET,
    trace_id: str | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    limit: int | Unset = 100,
) -> Response[Error | LogsResponse]:
    """Search logs, newest first.

    Args:
        project (str):
        service (str | Unset):
        severity (str | Unset):
        q (str | Unset):
        trace_id (str | Unset):
        from_ (str | Unset):
        to (str | Unset):
        limit (int | Unset):  Default: 100.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Error | LogsResponse]
    """

    kwargs = _get_kwargs(
        project=project,
        service=service,
        severity=severity,
        q=q,
        trace_id=trace_id,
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
    severity: str | Unset = UNSET,
    q: str | Unset = UNSET,
    trace_id: str | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    limit: int | Unset = 100,
) -> Error | LogsResponse | None:
    """Search logs, newest first.

    Args:
        project (str):
        service (str | Unset):
        severity (str | Unset):
        q (str | Unset):
        trace_id (str | Unset):
        from_ (str | Unset):
        to (str | Unset):
        limit (int | Unset):  Default: 100.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Error | LogsResponse
    """

    return sync_detailed(
        project=project,
        client=client,
        service=service,
        severity=severity,
        q=q,
        trace_id=trace_id,
        from_=from_,
        to=to,
        limit=limit,
    ).parsed


async def asyncio_detailed(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    service: str | Unset = UNSET,
    severity: str | Unset = UNSET,
    q: str | Unset = UNSET,
    trace_id: str | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    limit: int | Unset = 100,
) -> Response[Error | LogsResponse]:
    """Search logs, newest first.

    Args:
        project (str):
        service (str | Unset):
        severity (str | Unset):
        q (str | Unset):
        trace_id (str | Unset):
        from_ (str | Unset):
        to (str | Unset):
        limit (int | Unset):  Default: 100.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Error | LogsResponse]
    """

    kwargs = _get_kwargs(
        project=project,
        service=service,
        severity=severity,
        q=q,
        trace_id=trace_id,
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
    severity: str | Unset = UNSET,
    q: str | Unset = UNSET,
    trace_id: str | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    limit: int | Unset = 100,
) -> Error | LogsResponse | None:
    """Search logs, newest first.

    Args:
        project (str):
        service (str | Unset):
        severity (str | Unset):
        q (str | Unset):
        trace_id (str | Unset):
        from_ (str | Unset):
        to (str | Unset):
        limit (int | Unset):  Default: 100.

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Error | LogsResponse
    """

    return (
        await asyncio_detailed(
            project=project,
            client=client,
            service=service,
            severity=severity,
            q=q,
            trace_id=trace_id,
            from_=from_,
            to=to,
            limit=limit,
        )
    ).parsed
