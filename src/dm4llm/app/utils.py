from typing import Any, Union, get_args, get_origin

from pydantic import BaseModel


def _extract_fmt_and_values(
    val: Any,
    annotation: Any,
    max_elements: int,
    default_str_bytes: int,
) -> tuple[str, list[Any]]:
    origin = get_origin(annotation)
    args = get_args(annotation)

    # Optional[T] / Union[T, None]
    if origin is Union:
        valid_args = [a for a in args if a is not type(None)]
        target_type = valid_args[0] if valid_args else Any
        return _extract_fmt_and_values(
            val, target_type, max_elements, default_str_bytes
        )

    # Nested Pydantic Model
    if (
        isinstance(annotation, type) and issubclass(annotation, BaseModel)
    ) or isinstance(val, BaseModel):
        model_cls = (
            annotation
            if (
                isinstance(annotation, type)
                and issubclass(annotation, BaseModel)
            )
            else val.__class__
        )
        fmts: list[str] = []
        values: list[Any] = []
        for field_name, field_info in model_cls.model_fields.items():
            field_val = (
                getattr(val, field_name, None) if val is not None else None
            )
            sub_fmt, sub_vals = _extract_fmt_and_values(
                field_val,
                field_info.annotation,
                max_elements,
                default_str_bytes,
            )
            fmts.append(sub_fmt)
            values.extend(sub_vals)
        return "".join(fmts), values

    # Collections: list, set
    if origin in (list, set):
        elem_type = args[0] if args else Any
        val_list = list(val) if val is not None else []
        fmts = []
        values = []
        for i in range(max_elements):
            item_val = val_list[i] if i < len(val_list) else None
            sub_fmt, sub_vals = _extract_fmt_and_values(
                item_val, elem_type, max_elements, default_str_bytes
            )
            fmts.append(sub_fmt)
            values.extend(sub_vals)
        return "".join(fmts), values

    # Tuples: fixed or variadic
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            elem_type = args[0]
            val_list = list(val) if val is not None else []
            fmts = []
            values = []
            for i in range(max_elements):
                item_val = val_list[i] if i < len(val_list) else None
                sub_fmt, sub_vals = _extract_fmt_and_values(
                    item_val, elem_type, max_elements, default_str_bytes
                )
                fmts.append(sub_fmt)
                values.extend(sub_vals)
            return "".join(fmts), values
        else:
            val_tuple = tuple(val) if val is not None else ()
            fmts = []
            values = []
            for i, arg in enumerate(args):
                item_val = val_tuple[i] if i < len(val_tuple) else None
                sub_fmt, sub_vals = _extract_fmt_and_values(
                    item_val, arg, max_elements, default_str_bytes
                )
                fmts.append(sub_fmt)
                values.extend(sub_vals)
            return "".join(fmts), values

    # Dictionaries
    if origin is dict:
        key_type = args[0] if len(args) > 0 else Any
        val_type = args[1] if len(args) > 1 else Any
        items = list(val.items()) if val is not None else []
        fmts = []
        values = []
        for i in range(max_elements):
            k_val, v_val = items[i] if i < len(items) else (None, None)
            k_fmt, k_vals = _extract_fmt_and_values(
                k_val, key_type, max_elements, default_str_bytes
            )
            v_fmt, v_vals = _extract_fmt_and_values(
                v_val, val_type, max_elements, default_str_bytes
            )
            fmts.extend([k_fmt, v_fmt])
            values.extend(k_vals)
            values.extend(v_vals)
        return "".join(fmts), values

    # Scalar Primitives
    if annotation is bool or (
        isinstance(val, bool) and annotation in (bool, Any)
    ):
        return "?", [bool(val) if val is not None else False]

    if annotation is int or (isinstance(val, int) and annotation in (int, Any)):
        return "i", [int(val) if val is not None else 0]

    if annotation is float or (
        isinstance(val, float) and annotation in (float, Any)
    ):
        return "f", [float(val) if val is not None else 0.0]

    if annotation in (str, bytes) or isinstance(val, (str, bytes)):
        fmt = f"{default_str_bytes}s"
        if val is None:
            raw = b""
        elif isinstance(val, str):
            raw = val.encode("utf-8")[:default_str_bytes]
        else:
            raw = bytes(val)[:default_str_bytes]
        return fmt, [raw]

    # Fallback to 4-byte integer
    return "i", [0]


def _resolve_type_bytes(
    annotation: Any,
    max_elements: int,
    default_str_bytes: int,
    int_bytes: int,
    float_bytes: int,
) -> int:
    origin = get_origin(annotation)
    args = get_args(annotation)

    # Optional[T] or Union[T1, T2, ...]
    if origin is Union:
        valid_args = [a for a in args if a is not type(None)]
        if not valid_args:
            return 0
        # Allocate for the largest variant in the union
        return max(
            _resolve_type_bytes(
                a, max_elements, default_str_bytes, int_bytes, float_bytes
            )
            for a in valid_args
        )

    # Nested Pydantic Model
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return calculate_model_bytes(
            annotation,
            max_elements=max_elements,
            default_str_bytes=default_str_bytes,
            int_bytes=int_bytes,
            float_bytes=float_bytes,
            static=True,
        )

    # Collections: list, set
    if origin in (list, set):
        elem_type = args[0] if args else Any
        elem_size = _resolve_type_bytes(
            elem_type, max_elements, default_str_bytes, int_bytes, float_bytes
        )
        return max_elements * elem_size

    # Tuples: fixed (tuple[A, B]) or variadic (tuple[T, ...])
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            elem_size = _resolve_type_bytes(
                args[0], max_elements, default_str_bytes, int_bytes, float_bytes
            )
            return max_elements * elem_size
        return sum(
            _resolve_type_bytes(
                arg, max_elements, default_str_bytes, int_bytes, float_bytes
            )
            for arg in args
        )

    # Dictionaries: max_elements * (key_size + val_size)
    if origin is dict:
        key_type = args[0] if len(args) > 0 else Any
        val_type = args[1] if len(args) > 1 else Any
        entry_size = _resolve_type_bytes(
            key_type, max_elements, default_str_bytes, int_bytes, float_bytes
        ) + _resolve_type_bytes(
            val_type, max_elements, default_str_bytes, int_bytes, float_bytes
        )
        return max_elements * entry_size

    # Scalar primitives
    if annotation is int:
        return int_bytes
    if annotation is float:
        return float_bytes
    if annotation is bool:
        return 1
    if annotation in (str, bytes):
        return default_str_bytes

    return int_bytes  # Default fallback for untyped fields


def _resolve_instance_bytes(
    value: Any,
    max_elements: int,
    default_str_bytes: int,
    int_bytes: int,
    float_bytes: int,
) -> int:
    if value is None:
        return 0

    if isinstance(value, BaseModel):
        return calculate_model_bytes(
            value,
            max_elements=max_elements,
            default_str_bytes=default_str_bytes,
            int_bytes=int_bytes,
            float_bytes=float_bytes,
            static=False,
        )

    if isinstance(value, (list, tuple, set)):
        bounded_items = list(value)[:max_elements]
        return sum(
            _resolve_instance_bytes(
                item, max_elements, default_str_bytes, int_bytes, float_bytes
            )
            for item in bounded_items
        )

    if isinstance(value, dict):
        bounded_items = list(value.items())[:max_elements]
        return sum(
            _resolve_instance_bytes(
                k, max_elements, default_str_bytes, int_bytes, float_bytes
            )
            + _resolve_instance_bytes(
                v, max_elements, default_str_bytes, int_bytes, float_bytes
            )
            for k, v in bounded_items
        )

    if isinstance(value, bool):
        return 1
    if isinstance(value, int):
        return int_bytes
    if isinstance(value, float):
        return float_bytes
    if isinstance(value, (str, bytes)):
        return min(len(value), default_str_bytes)

    return int_bytes


def calculate_model_bytes(
    model: type[BaseModel] | BaseModel,
    *,
    max_elements: int = 16,
    default_str_bytes: int = 32,
    int_bytes: int = 4,
    float_bytes: int = 4,
    static: bool = True,
) -> int:
    """
    Calculates total byte footprint for a Pydantic model recursively.

    Parameters:
        model: Pydantic model class or instance.
        max_elements: Maximum number of elements counted for collections (lists, tuples, dicts).
        default_str_bytes: Allocated byte size for strings/bytes (char array size in C).
        int_bytes: Byte width of integers (4 for standard C int32, 8 for int64).
        float_bytes: Byte width of floating-point numbers (4 for float, 8 for double).
        static: If True, evaluates fixed capacity from type annotations (C struct sizing).
                If False, measures current instance contents bounded by max_elements.
    """
    is_instance = isinstance(model, BaseModel)

    if not static and is_instance:
        total = 0
        for field_name in model.model_fields.keys():
            val = getattr(model, field_name)
            total += _resolve_instance_bytes(
                val, max_elements, default_str_bytes, int_bytes, float_bytes
            )
        return total

    # Static schema evaluation
    model_cls = model.__class__ if is_instance else model
    total = 0
    for field_info in model_cls.model_fields.values():
        total += _resolve_type_bytes(
            field_info.annotation,
            max_elements,
            default_str_bytes,
            int_bytes,
            float_bytes,
        )
    return total
