"""Model for dumping Pydantic models.

See Also
--------
Roundtrip comments with ruamel.yaml
    https://yaml.readthedocs.io/en/latest/detail.html#round-trip-including-comments
    Currently, it's not possible to round-trip comments in `pydantic-yaml`.
    If you need to keep comments, you'll have to have parallel updating and validation.
"""

import codecs
import json
import os
import warnings
from collections.abc import Mapping, Sequence
from io import BytesIO, IOBase, StringIO
from pathlib import Path
from textwrap import dedent
from enum import Enum
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, RootModel, TypeAdapter
from pydantic.fields import FieldInfo
from ruamel.yaml import YAML, CommentedMap, CommentedSeq

CommentsOptions = Literal["fields-only", "models-only"] | bool


def as_yaml_comment(value: str | None) -> str | None:
    """Convert a value (e.g. docstring) into a YAML comment."""
    if value is None:
        return None
    lines = dedent(value.lstrip("\n").rstrip()).split("\n")
    return "\n".join([f"# {v}".strip() for v in lines])


T = TypeVar("T", bound=BaseModel)


def _get_doc(obj: BaseModel | FieldInfo | Any, opts: CommentsOptions) -> str | None:
    """Get documentation for the model or field, taking options into account."""
    if isinstance(obj, BaseModel):
        if opts in (True, "models-only"):
            return getattr(obj, "__doc__", None)
        return None
    elif isinstance(obj, FieldInfo):
        if opts in (True, "fields-only"):
            return obj.description
        return None
    return None


def _json_key(key: Any) -> Any:
    """Get the key as it appears after the JSON round-trip (JSON object keys are always strings)."""
    if isinstance(key, Enum):
        key = key.value
    if isinstance(key, str):
        return key
    if isinstance(key, bool):
        return "true" if key else "false"
    if key is None:
        return "null"
    return str(key)


def _serialized_name(fld_name: str, fld_info: FieldInfo, by_alias: bool | None, model: BaseModel) -> str:
    """Get the key under which the field is written in the YAML output."""
    if by_alias is None:
        by_alias = bool(type(model).model_config.get("serialize_by_alias", False))
    if by_alias:
        return fld_info.serialization_alias or fld_info.alias or fld_name
    return fld_name


def _add_descriptions(
    ystruct: CommentedMap | CommentedSeq,  # or other stuff...
    obj: BaseModel | Mapping | Sequence | Any,
    opts: CommentsOptions,
    by_alias: bool | None = None,
) -> None:
    """Add descriptions from the object to the yaml struct (modifying it).

    This will fail if `ystruct` and `obj` don't have the same structure.
    """
    # Add top-level comment
    top_lvl = _get_doc(obj, opts=opts)
    if top_lvl is not None:
        try:
            indent = ystruct.lc.col
        except Exception:
            indent = 0
        ystruct.yaml_set_start_comment(top_lvl, indent=indent)

    if isinstance(obj, BaseModel):
        if obj.__pydantic_root_model__:
            # RootModel should probably work
            assert isinstance(obj, RootModel), "Model incorrectly set as RootModel."
            obj = obj.root

    if isinstance(obj, BaseModel):
        # Add field information
        flds: dict[str, FieldInfo]

        if isinstance(obj, BaseModel):
            flds = type(obj).model_fields

        for fld_name, fld_info in flds.items():
            if not isinstance(ystruct, CommentedMap):
                raise NotImplementedError("Can't add field descriptions to non-mapping YAML structures.")
            key = _serialized_name(fld_name, fld_info, by_alias, obj)
            if key in ystruct.keys():
                # Add field description (if any/allowed)
                fld_desc = _get_doc(fld_info, opts=opts)
                if fld_desc is not None:
                    # Convert multi-line descriptions to single-line by replacing newlines with spaces
                    fld_desc_single = fld_desc.replace("\n", " ").strip()
                    ystruct.yaml_add_eol_comment(fld_desc_single, key=key)

                # Recurse into fields
                fld_obj = getattr(obj, fld_name, None)
                if isinstance(fld_obj, BaseModel | Sequence | Mapping) and not isinstance(fld_obj, str):
                    _add_descriptions(ystruct[key], fld_obj, opts=opts, by_alias=by_alias)
                # otherwise - no additional descriptions
    elif isinstance(obj, Sequence) and isinstance(ystruct, CommentedSeq):
        # Recurse into parts of the sequence; needed in cases of `list[dict[str, MyModel]]` and such
        for i, sub_obj in enumerate(obj):
            _add_descriptions(ystruct[i], sub_obj, opts=opts, by_alias=by_alias)
    elif isinstance(obj, Mapping) and isinstance(ystruct, CommentedMap):
        for key, sub_obj in obj.items():
            key = _json_key(key)
            if key in ystruct:
                _add_descriptions(ystruct[key], sub_obj, opts=opts, by_alias=by_alias)


def _write_yaml_model(
    stream: IOBase,
    model: BaseModel,
    *,
    add_comments: CommentsOptions = False,
    default_flow_style: bool | None = None,
    indent: int | None = None,
    map_indent: int | None = None,
    sequence_indent: int | None = None,
    sequence_dash_offset: int | None = None,
    custom_yaml_writer: YAML | None = None,
    **json_kwargs: Any,
) -> None:
    """Write YAML model to the stream object.

    This uses JSON dumping as an intermediary.

    Parameters
    ----------
    stream : IOBase
        The stream to write to.
    model : BaseModel
        The model to write.
    add_comments : False or True or "fields-only" or "models-only"
        Whether to add comments to the output YAML using fields and/or model descriptions.
    default_flow_style : bool
        Whether to use "flow style" (more human-readable).
        https://yaml.readthedocs.io/en/latest/detail.html?highlight=default_flow_style#indentation-of-block-sequences
    indent : None or int
        General indent value. Leave as None for the default.
    map_indent, sequence_indent, sequence_dash_offset : None or int
        More specific indent values.
    custom_yaml_writer : None or YAML
        An instance of ruamel.yaml.YAML (or a subclass) to use as the writer.
        The above options will be set on it, if given.
    json_kwargs : Any
        Keyword arguments to pass `model.model_dump_json()`.
    """
    if not isinstance(model, BaseModel):
        raise TypeError(f"Expected a Pydantic BaseModel, but got {type(model)}")
    json_val = model.model_dump_json(**json_kwargs)
    val = json.loads(json_val)
    # Allow setting custom writer
    if custom_yaml_writer is None:
        writer = YAML(typ="safe", pure=True)
    elif isinstance(custom_yaml_writer, YAML):
        writer = custom_yaml_writer
    else:
        raise TypeError(f"Please pass a YAML instance or subclass. Got {custom_yaml_writer!r}")
    # Set options
    if default_flow_style is not None:
        writer.default_flow_style = default_flow_style
    writer.indent(mapping=indent, sequence=indent, offset=indent)
    writer.indent(mapping=map_indent, sequence=sequence_indent, offset=sequence_dash_offset)
    # TODO: Configure writer further?
    if add_comments is False:
        writer.dump(val, stream)
    elif add_comments in (True, "fields-only", "models-only"):
        # We need to roundtrip!
        temp_stream = StringIO()
        writer.dump(val, temp_stream)
        rt_yaml = YAML(typ="rt", pure=True)
        ystruct = rt_yaml.load(temp_stream.getvalue())
        if isinstance(ystruct, CommentedMap | CommentedSeq):
            _add_descriptions(
                ystruct, obj=model, opts=add_comments, by_alias=json_kwargs.get("by_alias")
            )
            rt_yaml.dump(ystruct, stream)
        else:
            # Don't know what to do with this; just write the original value
            warnings.warn(
                "Failed to add comments to model; is not a map or sequence.",
                category=UserWarning,
            )
            writer.dump(val, stream)


def to_yaml_str(
    model: BaseModel,
    *,
    add_comments: CommentsOptions = False,
    default_flow_style: bool | None = False,
    indent: int | None = None,
    map_indent: int | None = None,
    sequence_indent: int | None = None,
    sequence_dash_offset: int | None = None,
    custom_yaml_writer: YAML | None = None,
    **json_kwargs: Any,
) -> str:
    """Generate a YAML string representation of the model.

    Parameters
    ----------
    model : BaseModel
        The model to convert.
    add_comments : False or "all" or "fields-only" or "models-only"
        Whether to add comments to the output YAML using fields and/or model descriptions.
    default_flow_style : bool
        Whether to use "flow style" (more human-readable).
        https://yaml.readthedocs.io/en/latest/detail.html?highlight=default_flow_style#indentation-of-block-sequences
    indent : None or int
        General indent value. Leave as None for the default.
    map_indent, sequence_indent, sequence_dash_offset : None or int
        More specific indent values.
    custom_yaml_writer : None or YAML
        An instance of ruamel.yaml.YAML (or a subclass) to use as the writer.
        The above options will be set on it, if given.
    json_kwargs : Any
        Keyword arguments to pass `model.model_dump_json()`.

    Notes
    -----
    This currently uses JSON dumping as an intermediary.
    This means that you can use `json_encoders` in your model.
    """
    stream = StringIO()
    _write_yaml_model(
        stream,
        model,
        add_comments=add_comments,
        default_flow_style=default_flow_style,
        indent=indent,
        map_indent=map_indent,
        sequence_indent=sequence_indent,
        sequence_dash_offset=sequence_dash_offset,
        custom_yaml_writer=custom_yaml_writer,
        **json_kwargs,
    )
    stream.seek(0)
    return stream.read()


def to_yaml_file(
    file: Path | str | IOBase,
    model: BaseModel,
    *,
    add_comments: CommentsOptions = False,
    default_flow_style: bool | None = False,
    indent: int | None = None,
    map_indent: int | None = None,
    sequence_indent: int | None = None,
    sequence_dash_offset: int | None = None,
    custom_yaml_writer: YAML | None = None,
    encoding: str = "utf-8",
    newline: str | None = "\n",
    **json_kwargs: Any,
) -> None:
    r"""Write a YAML file representation of the model.

    Parameters
    ----------
    file : Path or str or IOBase
        The file path or stream to write to.
    model : BaseModel
        The model to write.
    add_comments : False or "all" or "fields-only" or "models-only"
        Whether to add comments to the output YAML using fields and/or model descriptions.
    default_flow_style : bool
        Whether to use "flow style" (more human-readable).
        https://yaml.readthedocs.io/en/latest/detail.html?highlight=default_flow_style#indentation-of-block-sequences
    indent : None or int
        General indent value. Leave as None for the default.
    map_indent, sequence_indent, sequence_dash_offset : None or int
        More specific indent values.
    custom_yaml_writer : None or YAML
        An instance of ruamel.yaml.YAML (or a subclass) to use as the writer.
        The above options will be set on it, if given.
    encoding : str
        Character encoding of the file, when `file` is a path. Must be a valid Python codec name.
        Defaults to UTF-8, the YAML default, regardless of the platform's locale.
    newline : None or str
        Line ending of the file, when `file` is a path; same values as for `open()`.
        Defaults to "\n" on every platform; `None` uses the platform's line ending.
    json_kwargs : Any
        Keyword arguments to pass `model.model_dump_json()`.

    Notes
    -----
    This currently uses JSON dumping as an intermediary.
    This means that you can use `json_encoders` in your model.

    For a stream, `encoding` and `newline` are already set by how the stream was
    opened, so passing non-default values for them is an error.
    """
    if newline not in (None, "", "\n", "\r", "\r\n"):
        raise ValueError(f"Illegal newline value: {newline!r}")
    codecs.lookup(encoding)  # raises LookupError for an unknown encoding
    write_kwargs = dict(
        add_comments=add_comments,
        default_flow_style=default_flow_style,
        indent=indent,
        map_indent=map_indent,
        sequence_indent=sequence_indent,
        sequence_dash_offset=sequence_dash_offset,
        custom_yaml_writer=custom_yaml_writer,
        **json_kwargs,
    )
    if isinstance(file, IOBase):  # open file handle
        if encoding != "utf-8" or newline != "\n":
            raise ValueError(
                "`encoding` and `newline` only apply when writing to a path; "
                "for a stream, set them when opening it."
            )
        _write_yaml_model(file, model, **write_kwargs)  # type: ignore
        return

    if isinstance(file, str):  # local path to file
        file = Path(file).resolve()
    elif isinstance(file, Path):
        file = file.resolve()
    else:
        raise TypeError(f"Expected Path, str, or stream, but got {file!r}")

    # Serialize and encode fully before opening the file: opening it truncates it, so a
    # serialization or encoding error would otherwise wipe the existing contents (see #347).
    buffer = StringIO()
    _write_yaml_model(buffer, model, **write_kwargs)  # type: ignore
    text = buffer.getvalue()
    # Same line-ending translation as `open(..., newline=newline)` does on write.
    if newline is None:
        newline = os.linesep
    if newline not in ("", "\n"):
        text = text.replace("\n", newline)
    # Explicit encoding, rather than the platform's locale encoding (see #351).
    data = text.encode(encoding)
    file.write_bytes(data)


def parse_yaml_raw_as(model_type: type[T], raw: str | bytes | IOBase) -> T:
    """Parse raw YAML string as the passed model type.

    Parameters
    ----------
    model_type : Type[BaseModel]
        The resulting model type.
    raw : str or bytes or IOBase
        The YAML string or stream.
    """
    stream: IOBase
    if isinstance(raw, str):
        stream = StringIO(raw)
    elif isinstance(raw, bytes):
        stream = BytesIO(raw)
    elif isinstance(raw, IOBase):
        stream = raw
    else:
        raise TypeError(f"Expected str, bytes or IO, but got {raw!r}")
    reader = YAML(typ="safe", pure=True)  # YAML 1.2 support
    objects = reader.load(stream)
    ta = TypeAdapter(model_type)
    return ta.validate_python(objects)


def parse_yaml_file_as(model_type: type[T], file: Path | str | IOBase) -> T:
    """Parse YAML file as the passed model type.

    Parameters
    ----------
    model_type : Type[BaseModel]
        The resulting model type.
    file : Path or str or IOBase
        The file path or stream to read from.
    """
    # Short-circuit
    if isinstance(file, IOBase):
        return parse_yaml_raw_as(model_type, raw=file)

    if isinstance(file, str):
        file = Path(file).resolve()
    elif isinstance(file, Path):
        file = file.resolve()
    else:
        raise TypeError(f"Expected Path, str or IO, but got {file!r}")

    # Binary mode: the YAML parser detects the encoding from the BOM (defaulting to UTF-8),
    # as YAML 1.2 specifies, instead of using the platform's locale encoding (see #351).
    with file.open(mode="rb") as f:
        return parse_yaml_raw_as(model_type, f)
