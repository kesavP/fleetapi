from __future__ import annotations

import datetime
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.incident_timing import IncidentTiming


T = TypeVar("T", bound="Incident")


@_attrs_define
class Incident:
    """
    Attributes:
        id (str | Unset):
        project (str | Unset):
        title (str | Unset):
        app (str | Unset): The application id, e.g. /k8s/shop/checkout.
        severity (str | Unset): critical, warning or info.
        state (str | Unset):
        source (str | Unset): detected or manual.
        resolution (str | Unset): fixed, workaround, false_positive, duplicate or not_reproducible.
        summary (str | Unset):
        started_at (datetime.datetime | Unset):
        created_at (datetime.datetime | Unset):
        updated_at (datetime.datetime | Unset):
        acknowledged_at (datetime.datetime | Unset):
        mitigated_at (datetime.datetime | Unset):
        resolved_at (datetime.datetime | Unset):
        closed_at (datetime.datetime | Unset):
        reopened (int | Unset):
        timing (IncidentTiming | Unset): Seconds from the start to each milestone; absent when it has not happened.
    """

    id: str | Unset = UNSET
    project: str | Unset = UNSET
    title: str | Unset = UNSET
    app: str | Unset = UNSET
    severity: str | Unset = UNSET
    state: str | Unset = UNSET
    source: str | Unset = UNSET
    resolution: str | Unset = UNSET
    summary: str | Unset = UNSET
    started_at: datetime.datetime | Unset = UNSET
    created_at: datetime.datetime | Unset = UNSET
    updated_at: datetime.datetime | Unset = UNSET
    acknowledged_at: datetime.datetime | Unset = UNSET
    mitigated_at: datetime.datetime | Unset = UNSET
    resolved_at: datetime.datetime | Unset = UNSET
    closed_at: datetime.datetime | Unset = UNSET
    reopened: int | Unset = UNSET
    timing: IncidentTiming | Unset = UNSET
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        id = self.id

        project = self.project

        title = self.title

        app = self.app

        severity = self.severity

        state = self.state

        source = self.source

        resolution = self.resolution

        summary = self.summary

        started_at: str | Unset = UNSET
        if not isinstance(self.started_at, Unset):
            started_at = self.started_at.isoformat()

        created_at: str | Unset = UNSET
        if not isinstance(self.created_at, Unset):
            created_at = self.created_at.isoformat()

        updated_at: str | Unset = UNSET
        if not isinstance(self.updated_at, Unset):
            updated_at = self.updated_at.isoformat()

        acknowledged_at: str | Unset = UNSET
        if not isinstance(self.acknowledged_at, Unset):
            acknowledged_at = self.acknowledged_at.isoformat()

        mitigated_at: str | Unset = UNSET
        if not isinstance(self.mitigated_at, Unset):
            mitigated_at = self.mitigated_at.isoformat()

        resolved_at: str | Unset = UNSET
        if not isinstance(self.resolved_at, Unset):
            resolved_at = self.resolved_at.isoformat()

        closed_at: str | Unset = UNSET
        if not isinstance(self.closed_at, Unset):
            closed_at = self.closed_at.isoformat()

        reopened = self.reopened

        timing: dict[str, Any] | Unset = UNSET
        if not isinstance(self.timing, Unset):
            timing = self.timing.to_dict()

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update({})
        if id is not UNSET:
            field_dict["id"] = id
        if project is not UNSET:
            field_dict["project"] = project
        if title is not UNSET:
            field_dict["title"] = title
        if app is not UNSET:
            field_dict["app"] = app
        if severity is not UNSET:
            field_dict["severity"] = severity
        if state is not UNSET:
            field_dict["state"] = state
        if source is not UNSET:
            field_dict["source"] = source
        if resolution is not UNSET:
            field_dict["resolution"] = resolution
        if summary is not UNSET:
            field_dict["summary"] = summary
        if started_at is not UNSET:
            field_dict["started_at"] = started_at
        if created_at is not UNSET:
            field_dict["created_at"] = created_at
        if updated_at is not UNSET:
            field_dict["updated_at"] = updated_at
        if acknowledged_at is not UNSET:
            field_dict["acknowledged_at"] = acknowledged_at
        if mitigated_at is not UNSET:
            field_dict["mitigated_at"] = mitigated_at
        if resolved_at is not UNSET:
            field_dict["resolved_at"] = resolved_at
        if closed_at is not UNSET:
            field_dict["closed_at"] = closed_at
        if reopened is not UNSET:
            field_dict["reopened"] = reopened
        if timing is not UNSET:
            field_dict["timing"] = timing

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.incident_timing import IncidentTiming

        d = dict(src_dict)
        id = d.pop("id", UNSET)

        project = d.pop("project", UNSET)

        title = d.pop("title", UNSET)

        app = d.pop("app", UNSET)

        severity = d.pop("severity", UNSET)

        state = d.pop("state", UNSET)

        source = d.pop("source", UNSET)

        resolution = d.pop("resolution", UNSET)

        summary = d.pop("summary", UNSET)

        _started_at = d.pop("started_at", UNSET)
        started_at: datetime.datetime | Unset
        if isinstance(_started_at, Unset):
            started_at = UNSET
        else:
            started_at = datetime.datetime.fromisoformat(_started_at)

        _created_at = d.pop("created_at", UNSET)
        created_at: datetime.datetime | Unset
        if isinstance(_created_at, Unset):
            created_at = UNSET
        else:
            created_at = datetime.datetime.fromisoformat(_created_at)

        _updated_at = d.pop("updated_at", UNSET)
        updated_at: datetime.datetime | Unset
        if isinstance(_updated_at, Unset):
            updated_at = UNSET
        else:
            updated_at = datetime.datetime.fromisoformat(_updated_at)

        _acknowledged_at = d.pop("acknowledged_at", UNSET)
        acknowledged_at: datetime.datetime | Unset
        if isinstance(_acknowledged_at, Unset):
            acknowledged_at = UNSET
        else:
            acknowledged_at = datetime.datetime.fromisoformat(_acknowledged_at)

        _mitigated_at = d.pop("mitigated_at", UNSET)
        mitigated_at: datetime.datetime | Unset
        if isinstance(_mitigated_at, Unset):
            mitigated_at = UNSET
        else:
            mitigated_at = datetime.datetime.fromisoformat(_mitigated_at)

        _resolved_at = d.pop("resolved_at", UNSET)
        resolved_at: datetime.datetime | Unset
        if isinstance(_resolved_at, Unset):
            resolved_at = UNSET
        else:
            resolved_at = datetime.datetime.fromisoformat(_resolved_at)

        _closed_at = d.pop("closed_at", UNSET)
        closed_at: datetime.datetime | Unset
        if isinstance(_closed_at, Unset):
            closed_at = UNSET
        else:
            closed_at = datetime.datetime.fromisoformat(_closed_at)

        reopened = d.pop("reopened", UNSET)

        _timing = d.pop("timing", UNSET)
        timing: IncidentTiming | Unset
        if isinstance(_timing, Unset):
            timing = UNSET
        else:
            timing = IncidentTiming.from_dict(_timing)

        incident = cls(
            id=id,
            project=project,
            title=title,
            app=app,
            severity=severity,
            state=state,
            source=source,
            resolution=resolution,
            summary=summary,
            started_at=started_at,
            created_at=created_at,
            updated_at=updated_at,
            acknowledged_at=acknowledged_at,
            mitigated_at=mitigated_at,
            resolved_at=resolved_at,
            closed_at=closed_at,
            reopened=reopened,
            timing=timing,
        )

        incident.additional_properties = d
        return incident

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
