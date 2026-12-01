from http import HTTPStatus
from typing import Any
from urllib.parse import quote

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.error import Error
from ...models.spans_response import SpansResponse
from ...types import Response


def _get_kwargs(
    project: str,
    trace_id: str,
) -> dict[str, Any]:

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/projects/{project}/traces/{trace_id}".format(
            project=quote(str(project), safe=""),
            trace_id=quote(str(trace_id), safe=""),
        ),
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
    trace_id: str,
    *,
    client: AuthenticatedClient | Client,
) -> Response[Error | SpansResponse]:
    """All the spans of one trace, oldest first (at most 5000).

    Args:
        project (str):
        trace_id (str):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Error | SpansResponse]
    """

    kwargs = _get_kwargs(
        project=project,
        trace_id=trace_id,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    project: str,
    trace_id: str,
    *,
    client: AuthenticatedClient | Client,
) -> Error | SpansResponse | None:
    """All the spans of one trace, oldest first (at most 5000).

    Args:
        project (str):
        trace_id (str):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Error | SpansResponse
    """

    return sync_detailed(
        project=project,
        trace_id=trace_id,
        client=client,
    ).parsed


async def asyncio_detailed(
    project: str,
    trace_id: str,
    *,
    client: AuthenticatedClient | Client,
) -> Response[Error | SpansResponse]:
    """All the spans of one trace, oldest first (at most 5000).

    Args:
        project (str):
        trace_id (str):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Error | SpansResponse]
    """

    kwargs = _get_kwargs(
        project=project,
        trace_id=trace_id,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    project: str,
    trace_id: str,
    *,
    client: AuthenticatedClient | Client,
) -> Error | SpansResponse | None:
    """All the spans of one trace, oldest first (at most 5000).

    Args:
        project (str):
        trace_id (str):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Error | SpansResponse
    """

    return (
        await asyncio_detailed(
            project=project,
            trace_id=trace_id,
            client=client,
        )
    ).parsed
