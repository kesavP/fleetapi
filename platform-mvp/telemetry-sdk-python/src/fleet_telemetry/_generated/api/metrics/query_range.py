from http import HTTPStatus
from typing import Any
from urllib.parse import quote

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.error import Error
from ...models.metric_response import MetricResponse
from ...types import UNSET, Response, Unset


def _get_kwargs(
    project: str,
    *,
    name: str,
    match: list[str] | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    step: int | Unset = 0,
    rate: bool | Unset = UNSET,
    from_zero: bool | Unset = UNSET,
) -> dict[str, Any]:

    params: dict[str, Any] = {}

    params["name"] = name

    json_match: list[str] | Unset = UNSET
    if not isinstance(match, Unset):
        json_match = match

    params["match"] = json_match

    params["from"] = from_

    params["to"] = to

    params["step"] = step

    params["rate"] = rate

    params["from_zero"] = from_zero

    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/projects/{project}/metrics/query_range".format(
            project=quote(str(project), safe=""),
        ),
        "params": params,
    }

    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Error | MetricResponse | None:
    if response.status_code == 200:
        response_200 = MetricResponse.from_dict(response.json())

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
) -> Response[Error | MetricResponse]:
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
    name: str,
    match: list[str] | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    step: int | Unset = 0,
    rate: bool | Unset = UNSET,
    from_zero: bool | Unset = UNSET,
) -> Response[Error | MetricResponse]:
    """A metric's values over a time range, one series per label set.

    Args:
        project (str):
        name (str):
        match (list[str] | Unset):
        from_ (str | Unset):
        to (str | Unset):
        step (int | Unset):  Default: 0.
        rate (bool | Unset):
        from_zero (bool | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Error | MetricResponse]
    """

    kwargs = _get_kwargs(
        project=project,
        name=name,
        match=match,
        from_=from_,
        to=to,
        step=step,
        rate=rate,
        from_zero=from_zero,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    name: str,
    match: list[str] | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    step: int | Unset = 0,
    rate: bool | Unset = UNSET,
    from_zero: bool | Unset = UNSET,
) -> Error | MetricResponse | None:
    """A metric's values over a time range, one series per label set.

    Args:
        project (str):
        name (str):
        match (list[str] | Unset):
        from_ (str | Unset):
        to (str | Unset):
        step (int | Unset):  Default: 0.
        rate (bool | Unset):
        from_zero (bool | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Error | MetricResponse
    """

    return sync_detailed(
        project=project,
        client=client,
        name=name,
        match=match,
        from_=from_,
        to=to,
        step=step,
        rate=rate,
        from_zero=from_zero,
    ).parsed


async def asyncio_detailed(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    name: str,
    match: list[str] | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    step: int | Unset = 0,
    rate: bool | Unset = UNSET,
    from_zero: bool | Unset = UNSET,
) -> Response[Error | MetricResponse]:
    """A metric's values over a time range, one series per label set.

    Args:
        project (str):
        name (str):
        match (list[str] | Unset):
        from_ (str | Unset):
        to (str | Unset):
        step (int | Unset):  Default: 0.
        rate (bool | Unset):
        from_zero (bool | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Error | MetricResponse]
    """

    kwargs = _get_kwargs(
        project=project,
        name=name,
        match=match,
        from_=from_,
        to=to,
        step=step,
        rate=rate,
        from_zero=from_zero,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    name: str,
    match: list[str] | Unset = UNSET,
    from_: str | Unset = UNSET,
    to: str | Unset = UNSET,
    step: int | Unset = 0,
    rate: bool | Unset = UNSET,
    from_zero: bool | Unset = UNSET,
) -> Error | MetricResponse | None:
    """A metric's values over a time range, one series per label set.

    Args:
        project (str):
        name (str):
        match (list[str] | Unset):
        from_ (str | Unset):
        to (str | Unset):
        step (int | Unset):  Default: 0.
        rate (bool | Unset):
        from_zero (bool | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Error | MetricResponse
    """

    return (
        await asyncio_detailed(
            project=project,
            client=client,
            name=name,
            match=match,
            from_=from_,
            to=to,
            step=step,
            rate=rate,
            from_zero=from_zero,
        )
    ).parsed
