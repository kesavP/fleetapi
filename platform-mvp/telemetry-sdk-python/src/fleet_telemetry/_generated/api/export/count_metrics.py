from http import HTTPStatus
from typing import Any
from urllib.parse import quote

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.count_metrics_agg import CountMetricsAgg
from ...models.count_response import CountResponse
from ...models.error import Error
from ...types import UNSET, Response, Unset


def _get_kwargs(
    project: str,
    *,
    from_: str,
    to: str | Unset = UNSET,
    metric: list[str],
    match: list[str] | Unset = UNSET,
    step: int | Unset = 0,
    agg: CountMetricsAgg | Unset = UNSET,
) -> dict[str, Any]:

    params: dict[str, Any] = {}

    params["from"] = from_

    params["to"] = to

    json_metric = metric

    params["metric"] = json_metric

    json_match: list[str] | Unset = UNSET
    if not isinstance(match, Unset):
        json_match = match

    params["match"] = json_match

    params["step"] = step

    json_agg: str | Unset = UNSET
    if not isinstance(agg, Unset):
        json_agg = agg.value

    params["agg"] = json_agg

    params = {k: v for k, v in params.items() if v is not UNSET and v is not None}

    _kwargs: dict[str, Any] = {
        "method": "get",
        "url": "/projects/{project}/export/metrics/count".format(
            project=quote(str(project), safe=""),
        ),
        "params": params,
    }

    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> CountResponse | Error | None:
    if response.status_code == 200:
        response_200 = CountResponse.from_dict(response.json())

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

    if response.status_code == 502:
        response_502 = Error.from_dict(response.json())

        return response_502

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Response[CountResponse | Error]:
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
    metric: list[str],
    match: list[str] | Unset = UNSET,
    step: int | Unset = 0,
    agg: CountMetricsAgg | Unset = UNSET,
) -> Response[CountResponse | Error]:
    """How many rows exportMetrics would return for the same parameters, whatever the size.

    Args:
        project (str):
        from_ (str):
        to (str | Unset):
        metric (list[str]):
        match (list[str] | Unset):
        step (int | Unset):  Default: 0.
        agg (CountMetricsAgg | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[CountResponse | Error]
    """

    kwargs = _get_kwargs(
        project=project,
        from_=from_,
        to=to,
        metric=metric,
        match=match,
        step=step,
        agg=agg,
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
    metric: list[str],
    match: list[str] | Unset = UNSET,
    step: int | Unset = 0,
    agg: CountMetricsAgg | Unset = UNSET,
) -> CountResponse | Error | None:
    """How many rows exportMetrics would return for the same parameters, whatever the size.

    Args:
        project (str):
        from_ (str):
        to (str | Unset):
        metric (list[str]):
        match (list[str] | Unset):
        step (int | Unset):  Default: 0.
        agg (CountMetricsAgg | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        CountResponse | Error
    """

    return sync_detailed(
        project=project,
        client=client,
        from_=from_,
        to=to,
        metric=metric,
        match=match,
        step=step,
        agg=agg,
    ).parsed


async def asyncio_detailed(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    from_: str,
    to: str | Unset = UNSET,
    metric: list[str],
    match: list[str] | Unset = UNSET,
    step: int | Unset = 0,
    agg: CountMetricsAgg | Unset = UNSET,
) -> Response[CountResponse | Error]:
    """How many rows exportMetrics would return for the same parameters, whatever the size.

    Args:
        project (str):
        from_ (str):
        to (str | Unset):
        metric (list[str]):
        match (list[str] | Unset):
        step (int | Unset):  Default: 0.
        agg (CountMetricsAgg | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[CountResponse | Error]
    """

    kwargs = _get_kwargs(
        project=project,
        from_=from_,
        to=to,
        metric=metric,
        match=match,
        step=step,
        agg=agg,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    project: str,
    *,
    client: AuthenticatedClient | Client,
    from_: str,
    to: str | Unset = UNSET,
    metric: list[str],
    match: list[str] | Unset = UNSET,
    step: int | Unset = 0,
    agg: CountMetricsAgg | Unset = UNSET,
) -> CountResponse | Error | None:
    """How many rows exportMetrics would return for the same parameters, whatever the size.

    Args:
        project (str):
        from_ (str):
        to (str | Unset):
        metric (list[str]):
        match (list[str] | Unset):
        step (int | Unset):  Default: 0.
        agg (CountMetricsAgg | Unset):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        CountResponse | Error
    """

    return (
        await asyncio_detailed(
            project=project,
            client=client,
            from_=from_,
            to=to,
            metric=metric,
            match=match,
            step=step,
            agg=agg,
        )
    ).parsed
