from __future__ import annotations

import datetime
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar, cast

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.span_event_attributes_item import SpanEventAttributesItem
    from ..models.span_link_attributes_item import SpanLinkAttributesItem
    from ..models.span_resource_attributes import SpanResourceAttributes
    from ..models.span_span_attributes import SpanSpanAttributes


T = TypeVar("T", bound="Span")


@_attrs_define
class Span:
    """
    Attributes:
        time (datetime.datetime | Unset):
        trace_id (str | Unset):
        span_id (str | Unset):
        parent_span_id (str | Unset):
        trace_state (str | Unset):
        name (str | Unset):
        kind (str | Unset):
        service (str | Unset):
        duration_ns (int | Unset):
        status_code (str | Unset):
        status_message (str | Unset):
        resource_attributes (SpanResourceAttributes | Unset):
        span_attributes (SpanSpanAttributes | Unset):
        event_times (list[datetime.datetime] | Unset):
        event_names (list[str] | Unset):
        event_attributes (list[SpanEventAttributesItem] | Unset):
        link_trace_ids (list[str] | Unset):
        link_span_ids (list[str] | Unset):
        link_attributes (list[SpanLinkAttributesItem] | Unset):
    """

    time: datetime.datetime | Unset = UNSET
    trace_id: str | Unset = UNSET
    span_id: str | Unset = UNSET
    parent_span_id: str | Unset = UNSET
    trace_state: str | Unset = UNSET
    name: str | Unset = UNSET
    kind: str | Unset = UNSET
    service: str | Unset = UNSET
    duration_ns: int | Unset = UNSET
    status_code: str | Unset = UNSET
    status_message: str | Unset = UNSET
    resource_attributes: SpanResourceAttributes | Unset = UNSET
    span_attributes: SpanSpanAttributes | Unset = UNSET
    event_times: list[datetime.datetime] | Unset = UNSET
    event_names: list[str] | Unset = UNSET
    event_attributes: list[SpanEventAttributesItem] | Unset = UNSET
    link_trace_ids: list[str] | Unset = UNSET
    link_span_ids: list[str] | Unset = UNSET
    link_attributes: list[SpanLinkAttributesItem] | Unset = UNSET
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        time: str | Unset = UNSET
        if not isinstance(self.time, Unset):
            time = self.time.isoformat()

        trace_id = self.trace_id

        span_id = self.span_id

        parent_span_id = self.parent_span_id

        trace_state = self.trace_state

        name = self.name

        kind = self.kind

        service = self.service

        duration_ns = self.duration_ns

        status_code = self.status_code

        status_message = self.status_message

        resource_attributes: dict[str, Any] | Unset = UNSET
        if not isinstance(self.resource_attributes, Unset):
            resource_attributes = self.resource_attributes.to_dict()

        span_attributes: dict[str, Any] | Unset = UNSET
        if not isinstance(self.span_attributes, Unset):
            span_attributes = self.span_attributes.to_dict()

        event_times: list[str] | Unset = UNSET
        if not isinstance(self.event_times, Unset):
            event_times = []
            for event_times_item_data in self.event_times:
                event_times_item = event_times_item_data.isoformat()
                event_times.append(event_times_item)

        event_names: list[str] | Unset = UNSET
        if not isinstance(self.event_names, Unset):
            event_names = self.event_names

        event_attributes: list[dict[str, Any]] | Unset = UNSET
        if not isinstance(self.event_attributes, Unset):
            event_attributes = []
            for event_attributes_item_data in self.event_attributes:
                event_attributes_item = event_attributes_item_data.to_dict()
                event_attributes.append(event_attributes_item)

        link_trace_ids: list[str] | Unset = UNSET
        if not isinstance(self.link_trace_ids, Unset):
            link_trace_ids = self.link_trace_ids

        link_span_ids: list[str] | Unset = UNSET
        if not isinstance(self.link_span_ids, Unset):
            link_span_ids = self.link_span_ids

        link_attributes: list[dict[str, Any]] | Unset = UNSET
        if not isinstance(self.link_attributes, Unset):
            link_attributes = []
            for link_attributes_item_data in self.link_attributes:
                link_attributes_item = link_attributes_item_data.to_dict()
                link_attributes.append(link_attributes_item)

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update({})
        if time is not UNSET:
            field_dict["time"] = time
        if trace_id is not UNSET:
            field_dict["trace_id"] = trace_id
        if span_id is not UNSET:
            field_dict["span_id"] = span_id
        if parent_span_id is not UNSET:
            field_dict["parent_span_id"] = parent_span_id
        if trace_state is not UNSET:
            field_dict["trace_state"] = trace_state
        if name is not UNSET:
            field_dict["name"] = name
        if kind is not UNSET:
            field_dict["kind"] = kind
        if service is not UNSET:
            field_dict["service"] = service
        if duration_ns is not UNSET:
            field_dict["duration_ns"] = duration_ns
        if status_code is not UNSET:
            field_dict["status_code"] = status_code
        if status_message is not UNSET:
            field_dict["status_message"] = status_message
        if resource_attributes is not UNSET:
            field_dict["resource_attributes"] = resource_attributes
        if span_attributes is not UNSET:
            field_dict["span_attributes"] = span_attributes
        if event_times is not UNSET:
            field_dict["event_times"] = event_times
        if event_names is not UNSET:
            field_dict["event_names"] = event_names
        if event_attributes is not UNSET:
            field_dict["event_attributes"] = event_attributes
        if link_trace_ids is not UNSET:
            field_dict["link_trace_ids"] = link_trace_ids
        if link_span_ids is not UNSET:
            field_dict["link_span_ids"] = link_span_ids
        if link_attributes is not UNSET:
            field_dict["link_attributes"] = link_attributes

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.span_event_attributes_item import SpanEventAttributesItem
        from ..models.span_link_attributes_item import SpanLinkAttributesItem
        from ..models.span_resource_attributes import SpanResourceAttributes
        from ..models.span_span_attributes import SpanSpanAttributes

        d = dict(src_dict)
        _time = d.pop("time", UNSET)
        time: datetime.datetime | Unset
        if isinstance(_time, Unset):
            time = UNSET
        else:
            time = datetime.datetime.fromisoformat(_time)

        trace_id = d.pop("trace_id", UNSET)

        span_id = d.pop("span_id", UNSET)

        parent_span_id = d.pop("parent_span_id", UNSET)

        trace_state = d.pop("trace_state", UNSET)

        name = d.pop("name", UNSET)

        kind = d.pop("kind", UNSET)

        service = d.pop("service", UNSET)

        duration_ns = d.pop("duration_ns", UNSET)

        status_code = d.pop("status_code", UNSET)

        status_message = d.pop("status_message", UNSET)

        _resource_attributes = d.pop("resource_attributes", UNSET)
        resource_attributes: SpanResourceAttributes | Unset
        if isinstance(_resource_attributes, Unset):
            resource_attributes = UNSET
        else:
            resource_attributes = SpanResourceAttributes.from_dict(_resource_attributes)

        _span_attributes = d.pop("span_attributes", UNSET)
        span_attributes: SpanSpanAttributes | Unset
        if isinstance(_span_attributes, Unset):
            span_attributes = UNSET
        else:
            span_attributes = SpanSpanAttributes.from_dict(_span_attributes)

        _event_times = d.pop("event_times", UNSET)
        event_times: list[datetime.datetime] | Unset = UNSET
        if _event_times is not UNSET:
            event_times = []
            for event_times_item_data in _event_times:
                event_times_item = datetime.datetime.fromisoformat(
                    event_times_item_data
                )

                event_times.append(event_times_item)

        event_names = cast(list[str], d.pop("event_names", UNSET))

        _event_attributes = d.pop("event_attributes", UNSET)
        event_attributes: list[SpanEventAttributesItem] | Unset = UNSET
        if _event_attributes is not UNSET:
            event_attributes = []
            for event_attributes_item_data in _event_attributes:
                event_attributes_item = SpanEventAttributesItem.from_dict(
                    event_attributes_item_data
                )

                event_attributes.append(event_attributes_item)

        link_trace_ids = cast(list[str], d.pop("link_trace_ids", UNSET))

        link_span_ids = cast(list[str], d.pop("link_span_ids", UNSET))

        _link_attributes = d.pop("link_attributes", UNSET)
        link_attributes: list[SpanLinkAttributesItem] | Unset = UNSET
        if _link_attributes is not UNSET:
            link_attributes = []
            for link_attributes_item_data in _link_attributes:
                link_attributes_item = SpanLinkAttributesItem.from_dict(
                    link_attributes_item_data
                )

                link_attributes.append(link_attributes_item)

        span = cls(
            time=time,
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id=parent_span_id,
            trace_state=trace_state,
            name=name,
            kind=kind,
            service=service,
            duration_ns=duration_ns,
            status_code=status_code,
            status_message=status_message,
            resource_attributes=resource_attributes,
            span_attributes=span_attributes,
            event_times=event_times,
            event_names=event_names,
            event_attributes=event_attributes,
            link_trace_ids=link_trace_ids,
            link_span_ids=link_span_ids,
            link_attributes=link_attributes,
        )

        span.additional_properties = d
        return span

    @property
    def additional_keys(self) -> list[str]:
        return list(self.additional_properties.keys())

    def __getitem__(self, key: str) -> Any:
        return self.additional_properties[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.additional_properties[key] = value

    def __delitem__(self, key: str) -> None:
        del self.additional_properties[key]

    def __contains__(self, key: str) -> bool:
        return key in self.additional_properties
