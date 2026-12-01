from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar, cast

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.export_description_datasets import ExportDescriptionDatasets


T = TypeVar("T", bound="ExportDescription")


@_attrs_define
class ExportDescription:
    """
    Attributes:
        datasets (ExportDescriptionDatasets | Unset):
        formats (list[str] | Unset):
        max_range_seconds (int | Unset):
        max_rows (int | Unset):
        concurrency (int | Unset):
        range_ (str | Unset):
    """

    datasets: ExportDescriptionDatasets | Unset = UNSET
    formats: list[str] | Unset = UNSET
    max_range_seconds: int | Unset = UNSET
    max_rows: int | Unset = UNSET
    concurrency: int | Unset = UNSET
    range_: str | Unset = UNSET
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        datasets: dict[str, Any] | Unset = UNSET
        if not isinstance(self.datasets, Unset):
            datasets = self.datasets.to_dict()

        formats: list[str] | Unset = UNSET
        if not isinstance(self.formats, Unset):
            formats = self.formats

        max_range_seconds = self.max_range_seconds

        max_rows = self.max_rows

        concurrency = self.concurrency

        range_ = self.range_

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update({})
        if datasets is not UNSET:
            field_dict["datasets"] = datasets
        if formats is not UNSET:
            field_dict["formats"] = formats
        if max_range_seconds is not UNSET:
            field_dict["max_range_seconds"] = max_range_seconds
        if max_rows is not UNSET:
            field_dict["max_rows"] = max_rows
        if concurrency is not UNSET:
            field_dict["concurrency"] = concurrency
        if range_ is not UNSET:
            field_dict["range"] = range_

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.export_description_datasets import ExportDescriptionDatasets

        d = dict(src_dict)
        _datasets = d.pop("datasets", UNSET)
        datasets: ExportDescriptionDatasets | Unset
        if isinstance(_datasets, Unset):
            datasets = UNSET
        else:
            datasets = ExportDescriptionDatasets.from_dict(_datasets)

        formats = cast(list[str], d.pop("formats", UNSET))

        max_range_seconds = d.pop("max_range_seconds", UNSET)

        max_rows = d.pop("max_rows", UNSET)

        concurrency = d.pop("concurrency", UNSET)

        range_ = d.pop("range", UNSET)

        export_description = cls(
            datasets=datasets,
            formats=formats,
            max_range_seconds=max_range_seconds,
            max_rows=max_rows,
            concurrency=concurrency,
            range_=range_,
        )

        export_description.additional_properties = d
        return export_description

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
