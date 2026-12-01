from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..types import UNSET, Unset

T = TypeVar("T", bound="IncidentTiming")


@_attrs_define
class IncidentTiming:
    """Seconds from the start to each milestone; absent when it has not happened.

    Attributes:
        detect_seconds (int | Unset):
        acknowledge_seconds (int | Unset):
        mitigate_seconds (int | Unset):
        resolve_seconds (int | Unset):
    """

    detect_seconds: int | Unset = UNSET
    acknowledge_seconds: int | Unset = UNSET
    mitigate_seconds: int | Unset = UNSET
    resolve_seconds: int | Unset = UNSET
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        detect_seconds = self.detect_seconds

        acknowledge_seconds = self.acknowledge_seconds

        mitigate_seconds = self.mitigate_seconds

        resolve_seconds = self.resolve_seconds

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update({})
        if detect_seconds is not UNSET:
            field_dict["detect_seconds"] = detect_seconds
        if acknowledge_seconds is not UNSET:
            field_dict["acknowledge_seconds"] = acknowledge_seconds
        if mitigate_seconds is not UNSET:
            field_dict["mitigate_seconds"] = mitigate_seconds
        if resolve_seconds is not UNSET:
            field_dict["resolve_seconds"] = resolve_seconds

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        detect_seconds = d.pop("detect_seconds", UNSET)

        acknowledge_seconds = d.pop("acknowledge_seconds", UNSET)

        mitigate_seconds = d.pop("mitigate_seconds", UNSET)

        resolve_seconds = d.pop("resolve_seconds", UNSET)

        incident_timing = cls(
            detect_seconds=detect_seconds,
            acknowledge_seconds=acknowledge_seconds,
            mitigate_seconds=mitigate_seconds,
            resolve_seconds=resolve_seconds,
        )

        incident_timing.additional_properties = d
        return incident_timing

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
