from __future__ import annotations

import datetime
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.log_record_log_attributes import LogRecordLogAttributes
    from ..models.log_record_resource_attributes import LogRecordResourceAttributes


T = TypeVar("T", bound="LogRecord")


@_attrs_define
class LogRecord:
    """
    Attributes:
        time (datetime.datetime | Unset):
        trace_id (str | Unset):
        span_id (str | Unset):
        severity (str | Unset):
        severity_number (int | Unset):
        service (str | Unset):
        body (str | Unset):
        resource_attributes (LogRecordResourceAttributes | Unset):
        log_attributes (LogRecordLogAttributes | Unset):
    """

    time: datetime.datetime | Unset = UNSET
    trace_id: str | Unset = UNSET
    span_id: str | Unset = UNSET
    severity: str | Unset = UNSET
    severity_number: int | Unset = UNSET
    service: str | Unset = UNSET
    body: str | Unset = UNSET
    resource_attributes: LogRecordResourceAttributes | Unset = UNSET
    log_attributes: LogRecordLogAttributes | Unset = UNSET
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        time: str | Unset = UNSET
        if not isinstance(self.time, Unset):
            time = self.time.isoformat()

        trace_id = self.trace_id

        span_id = self.span_id

        severity = self.severity

        severity_number = self.severity_number

        service = self.service

        body = self.body

        resource_attributes: dict[str, Any] | Unset = UNSET
        if not isinstance(self.resource_attributes, Unset):
            resource_attributes = self.resource_attributes.to_dict()

        log_attributes: dict[str, Any] | Unset = UNSET
        if not isinstance(self.log_attributes, Unset):
            log_attributes = self.log_attributes.to_dict()

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update({})
        if time is not UNSET:
            field_dict["time"] = time
        if trace_id is not UNSET:
            field_dict["trace_id"] = trace_id
        if span_id is not UNSET:
            field_dict["span_id"] = span_id
        if severity is not UNSET:
            field_dict["severity"] = severity
        if severity_number is not UNSET:
            field_dict["severity_number"] = severity_number
        if service is not UNSET:
            field_dict["service"] = service
        if body is not UNSET:
            field_dict["body"] = body
        if resource_attributes is not UNSET:
            field_dict["resource_attributes"] = resource_attributes
        if log_attributes is not UNSET:
            field_dict["log_attributes"] = log_attributes

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.log_record_log_attributes import LogRecordLogAttributes
        from ..models.log_record_resource_attributes import LogRecordResourceAttributes

        d = dict(src_dict)
        _time = d.pop("time", UNSET)
        time: datetime.datetime | Unset
        if isinstance(_time, Unset):
            time = UNSET
        else:
            time = datetime.datetime.fromisoformat(_time)

        trace_id = d.pop("trace_id", UNSET)

        span_id = d.pop("span_id", UNSET)

        severity = d.pop("severity", UNSET)

        severity_number = d.pop("severity_number", UNSET)

        service = d.pop("service", UNSET)

        body = d.pop("body", UNSET)

        _resource_attributes = d.pop("resource_attributes", UNSET)
        resource_attributes: LogRecordResourceAttributes | Unset
        if isinstance(_resource_attributes, Unset):
            resource_attributes = UNSET
        else:
            resource_attributes = LogRecordResourceAttributes.from_dict(
                _resource_attributes
            )

        _log_attributes = d.pop("log_attributes", UNSET)
        log_attributes: LogRecordLogAttributes | Unset
        if isinstance(_log_attributes, Unset):
            log_attributes = UNSET
        else:
            log_attributes = LogRecordLogAttributes.from_dict(_log_attributes)

        log_record = cls(
            time=time,
            trace_id=trace_id,
            span_id=span_id,
            severity=severity,
            severity_number=severity_number,
            service=service,
            body=body,
            resource_attributes=resource_attributes,
            log_attributes=log_attributes,
        )

        log_record.additional_properties = d
        return log_record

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
