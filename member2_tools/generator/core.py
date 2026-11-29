"""ep and three-point bva generator driven by an openapi 3 document.

what it does, in plain words:
  1. loads a spec (yaml or json) and finds every operation that has a json request body
  2. looks at each field in that body (type, min, max, enum, ...)
  3. produces test values: valid and invalid equivalence partitions (ep) and,
     for numbers and strings with limits, below / at / above values (bva)
  4. returns everything as plain dicts so it can be saved as json or fed to pytest

the generator never calls the api and never imports django. it only reads the spec.
"""
import json
from pathlib import Path

GENERATOR_VERSION = "1.0"

SUPPORTED_TYPES = ("integer", "string", "boolean")
HTTP_METHODS = ("get", "post", "put", "patch", "delete")

# keywords the generator understands. anything else is reported as "ignored" so
# nobody assumes a constraint (like pattern) was tested when it was not.
UNDERSTOOD_KEYWORDS = {
    "type", "minimum", "maximum", "minLength", "maxLength", "enum", "default",
    "example", "description", "title",
    "x-invalid-status", "x-reference", "x-dynamic-maximum",
    "x-numeric-string-accepted", "x-enforced",
}

# fixed filler values, kept constant so output is reproducible run after run
NOT_IN_ENUM = "not-in-enum"
UNKNOWN_REF_PREFIX = "no-such-"
STRING_FILLER = "a"


class GeneratorError(Exception):
    """raised when the spec cannot be read or uses something we do not support."""


# ---------------------------------------------------------------- loading

def load_spec(path):
    path = Path(path)
    if not path.exists():
        raise GeneratorError("spec file not found: %s" % path)
    text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix in (".yaml", ".yml"):
        try:
            import yaml
        except ImportError:
            raise GeneratorError("pyyaml is needed to read yaml specs (pip install pyyaml)")
        data = yaml.safe_load(text)
    elif suffix == ".json":
        data = json.loads(text)
    else:
        raise GeneratorError("unsupported spec extension: %s" % suffix)
    if not isinstance(data, dict) or not str(data.get("openapi", "")).startswith("3"):
        raise GeneratorError("not an openapi 3.x document: %s" % path)
    return data


def resolve_ref(spec, node):
    """follow local $ref pointers ('#/components/schemas/X') until a real schema appears."""
    seen = set()
    while isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        if not ref.startswith("#/"):
            raise GeneratorError("only local refs are supported, got %r" % ref)
        if ref in seen:
            raise GeneratorError("circular $ref: %s" % ref)
        seen.add(ref)
        target = spec
        for part in ref[2:].split("/"):
            try:
                target = target[part]
            except (KeyError, TypeError):
                raise GeneratorError("broken $ref: %s" % ref)
        node = target
    return node


def list_operations(spec):
    """yield (method, path, operation) for every operation in the spec."""
    for path, item in (spec.get("paths") or {}).items():
        for method in HTTP_METHODS:
            if method in item:
                yield method.upper(), path, item[method]


def success_status(operation):
    codes = sorted(c for c in (operation.get("responses") or {}) if str(c).startswith("2"))
    return int(codes[0]) if codes else 200


# ---------------------------------------------------------------- fields

def request_fields(spec, operation):
    """return the json body fields of an operation as a list of dicts.

    each dict: name, schema (resolved), required (bool), required_when (text or None)
    """
    body = operation.get("requestBody")
    if not body:
        return []
    body = resolve_ref(spec, body)
    media = (body.get("content") or {}).get("application/json")
    if not media or "schema" not in media:
        return []
    schema = resolve_ref(spec, media["schema"])
    required = set(schema.get("required") or [])
    required_when = schema.get("x-required-when") or {}
    fields = []
    for name, prop in (schema.get("properties") or {}).items():
        fields.append({
            "name": name,
            "schema": resolve_ref(spec, prop),
            "required": name in required,
            "required_when": required_when.get(name),
        })
    return fields


def describe_constraints(schema):
    keys = ("type", "minimum", "maximum", "minLength", "maxLength", "enum", "default",
            "x-reference", "x-dynamic-maximum", "x-numeric-string-accepted", "x-enforced",
            "x-invalid-status")
    return {k: schema[k] for k in keys if k in schema}


# ---------------------------------------------------------------- case building

class _CaseMaker:
    """small helper that stamps the shared fields onto every case for one field."""

    def __init__(self, operation_label, field, ok_status):
        self.operation = operation_label
        self.field = field
        self.ok_status = ok_status
        self.invalid_status = int(field["schema"].get("x-invalid-status", 400))
        self.enforced = bool(field["schema"].get("x-enforced", True))
        self.cases = []
        self._seen = {}

    def add(self, code, technique, validity, explanation, value=None, omit=False, relative=None):
        # same field + same concrete value is only listed once. the first case keeps the slot
        # and remembers which other partitions the value also stands for, so nothing is lost.
        marker = ("omit",) if omit else (("rel", relative["name"], relative["offset"]) if relative
                                        else ("val", json.dumps(value, sort_keys=True)))
        if marker in self._seen:
            self._seen[marker].setdefault("also_represents", []).append(code)
            return
        case = {
            "id": "%s|%s|%s" % (self.operation, self.field["name"], code),
            "operation": self.operation,
            "field": self.field["name"],
            "code": code,
            "technique": technique,
            "validity": validity,
            "partition": explanation[0],
            "explanation": explanation[1],
            "omit": omit,
            "value": None if (omit or relative) else value,
            "relative_to": relative,
            "expected_status": self.ok_status if validity == "valid" else self.invalid_status,
            "enforced": self.enforced,
        }
        self._seen[marker] = case
        self.cases.append(case)


def _omitted_case(maker, field):
    schema = field["schema"]
    if field["required"]:
        maker.add("ep.omitted", "EP", "invalid",
                  ("field missing", "the field is required, so leaving it out must be rejected"), omit=True)
    elif field.get("required_when"):
        maker.add("ep.omitted", "EP", "invalid",
                  ("field missing (needed when: %s)" % field["required_when"],
                   "optional in the schema but required in this situation, so leaving it out must be rejected"),
                  omit=True)
    else:
        default = schema.get("default", "no default")
        maker.add("ep.omitted", "EP", "valid",
                  ("field missing, optional", "the field is optional; the server falls back to its default (%s)" % (default,)),
                  omit=True)


def _wrong_type_cases(maker, own_type, skip=()):
    """values of a different json type than the field declares. all invalid."""
    pool = [
        ("string", "ep.invalid.type.string", "abc", "a text value"),
        ("decimal", "ep.invalid.type.decimal", 1.5, "a decimal number"),
        ("boolean", "ep.invalid.type.boolean", True, "a json boolean"),
        ("null", "ep.invalid.type.null", None, "null"),
        ("array", "ep.invalid.type.array", [], "an empty array"),
        ("object", "ep.invalid.type.object", {}, "an empty object"),
    ]
    for kind, code, value, label in pool:
        if kind in skip:
            continue
        maker.add(code, "EP", "invalid",
                  ("wrong type: %s" % kind, "%s where a %s is expected, so it must be rejected" % (label, own_type)),
                  value=value)


def _integer_cases(maker, field):
    s = field["schema"]
    lo, hi = s.get("minimum"), s.get("maximum")
    dyn = s.get("x-dynamic-maximum")

    # three-point bva on the declared minimum
    if lo is not None:
        maker.add("bva.lower.below", "BVA", "invalid",
                  ("below minimum (%s)" % lo, "one under the minimum %s; the biggest value that must be rejected" % lo),
                  value=lo - 1)
        maker.add("bva.lower.at", "BVA", "valid",
                  ("at minimum (%s)" % lo, "exactly the minimum %s; the smallest value that must be accepted" % lo),
                  value=lo)
        maker.add("bva.lower.above", "BVA", "valid",
                  ("just above minimum (%s)" % lo, "one over the minimum %s; still accepted" % lo),
                  value=lo + 1)
    # three-point bva on the declared maximum
    if hi is not None:
        maker.add("bva.upper.below", "BVA", "valid",
                  ("just below maximum (%s)" % hi, "one under the maximum %s; still accepted" % hi),
                  value=hi - 1)
        maker.add("bva.upper.at", "BVA", "valid",
                  ("at maximum (%s)" % hi, "exactly the maximum %s; the biggest value that must be accepted" % hi),
                  value=hi)
        maker.add("bva.upper.above", "BVA", "invalid",
                  ("above maximum (%s)" % hi, "one over the maximum %s; the smallest value that must be rejected" % hi),
                  value=hi + 1)
    # boundary that depends on live data: the test resolves "stock + offset" at run time
    if dyn:
        for offset, code, validity, word in ((-1, "below", "valid", "one under"),
                                             (0, "at", "valid", "exactly equal to"),
                                             (1, "above", "invalid", "one over")):
            maker.add("bva.dynamic.%s" % code, "BVA", validity,
                      ("%s the %s" % (word, dyn.replace("_", " ")),
                       "value is %s the current %s (resolved by the test at run time)" % (word, dyn.replace("_", " "))),
                      relative={"name": dyn, "offset": offset})

    # equivalence partitions
    if lo is not None and hi is not None:
        nominal = (lo + hi) // 2
    elif lo is not None:
        nominal = lo + 4
    elif hi is not None:
        nominal = hi - 4
    else:
        nominal = 10
    maker.add("ep.valid.nominal", "EP", "valid",
              ("valid whole number", "a typical in-range integer (%s), away from every boundary" % nominal),
              value=nominal)
    if s.get("x-numeric-string-accepted"):
        maker.add("ep.valid.numeric_string", "EP", "valid",
                  ("numeric string", "the code reads quantities with int(str(x)), so the text %r is accepted like a number" % str(nominal)),
                  value=str(nominal))
    if lo is not None:
        maker.add("ep.invalid.below_range", "EP", "invalid",
                  ("far below range", "a number well under the minimum %s" % lo), value=lo - 5)
    if hi is not None:
        maker.add("ep.invalid.above_range", "EP", "invalid",
                  ("far above range", "a number well over the maximum %s" % hi), value=hi + 10)
    _wrong_type_cases(maker, "whole number")
    _omitted_case(maker, field)


def _string_length_bva(maker, lo, hi):
    # three-point bva on string length (runs before the ep values on purpose)
    if lo is not None:
        if lo - 1 >= 0:
            maker.add("bva.length.lower.below", "BVA", "invalid",
                      ("length below minimum (%s)" % lo, "%d characters, one under minLength" % (lo - 1)),
                      value=STRING_FILLER * (lo - 1))
        maker.add("bva.length.lower.at", "BVA", "valid",
                  ("length at minimum (%s)" % lo, "%d characters, exactly minLength" % lo), value=STRING_FILLER * lo)
        maker.add("bva.length.lower.above", "BVA", "valid",
                  ("length just above minimum", "%d characters, one over minLength" % (lo + 1)),
                  value=STRING_FILLER * (lo + 1))
    if hi is not None:
        maker.add("bva.length.upper.below", "BVA", "valid",
                  ("length just below maximum", "%d characters, one under maxLength" % (hi - 1)),
                  value=STRING_FILLER * (hi - 1))
        maker.add("bva.length.upper.at", "BVA", "valid",
                  ("length at maximum (%s)" % hi, "%d characters, exactly maxLength" % hi), value=STRING_FILLER * hi)
        maker.add("bva.length.upper.above", "BVA", "invalid",
                  ("length above maximum (%s)" % hi, "%d characters, one over maxLength" % (hi + 1)),
                  value=STRING_FILLER * (hi + 1))


def _string_cases(maker, field):
    s = field["schema"]
    lo, hi = s.get("minLength"), s.get("maxLength")
    _string_length_bva(maker, lo, hi)
    enum = s.get("enum")
    ref = s.get("x-reference")
    example = s.get("example", "sample")

    if enum:
        for member in enum:
            maker.add("ep.valid.enum.%s" % member, "EP", "valid",
                      ("enum member %r" % member, "one of the allowed values %s" % list(enum)),
                      value=member)
        first = str(enum[0])
        variant = first.upper() if first.upper() != first else first.lower()
        maker.add("ep.invalid.enum.not_listed", "EP", "invalid",
                  ("not in the enum", "text that is not one of %s" % list(enum)), value=NOT_IN_ENUM)
        maker.add("ep.invalid.enum.case_variant", "EP", "invalid",
                  ("wrong letter case", "%r differs from the allowed %r only by letter case" % (variant, first)),
                  value=variant)
        maker.add("ep.invalid.enum.empty", "EP", "invalid",
                  ("empty string", "an empty string is not an enum member"), value="")
        _wrong_type_cases(maker, "string", skip=("string",))
    elif ref:
        maker.add("ep.valid.existing_reference", "EP", "valid",
                  ("existing reference (%s)" % ref, "%r points at a record that exists" % example),
                  value=example)
        maker.add("ep.invalid.unknown_reference", "EP", "invalid",
                  ("well-formed but unknown (%s)" % ref, "a normal looking string that matches no record"),
                  value=UNKNOWN_REF_PREFIX + field["name"])
        maker.add("ep.invalid.empty", "EP", "invalid",
                  ("empty string", "an empty string cannot match any record"), value="")
        _wrong_type_cases(maker, "string", skip=("string",))
    else:
        maker.add("ep.valid.nominal", "EP", "valid",
                  ("valid string", "a typical string of normal length"), value=example)
        if lo is None or lo == 0:
            maker.add("ep.valid.empty", "EP", "valid",
                      ("empty string", "no minimum length is declared, so empty is allowed"), value="")
        _wrong_type_cases(maker, "string", skip=("string",))

    _omitted_case(maker, field)


def _boolean_cases(maker, field):
    maker.add("ep.valid.true", "EP", "valid", ("boolean true", "json true"), value=True)
    maker.add("ep.valid.false", "EP", "valid", ("boolean false", "json false"), value=False)
    # note: 1/0 are left out on purpose, django treats them as valid booleans
    maker.add("ep.invalid.type.string", "EP", "invalid",
              ("wrong type: string", "the text 'abc' is not a boolean"), value="abc")
    maker.add("ep.invalid.type.null", "EP", "invalid",
              ("wrong type: null", "null is not a boolean"), value=None)
    maker.add("ep.invalid.type.array", "EP", "invalid",
              ("wrong type: array", "an empty array is not a boolean"), value=[])
    maker.add("ep.invalid.type.object", "EP", "invalid",
              ("wrong type: object", "an empty object is not a boolean"), value={})
    _omitted_case(maker, field)


def generate_field_cases(operation_label, field, ok_status):
    ftype = field["schema"].get("type")
    if ftype not in SUPPORTED_TYPES:
        raise GeneratorError("field %r has unsupported type %r (supported: %s)"
                             % (field["name"], ftype, ", ".join(SUPPORTED_TYPES)))
    maker = _CaseMaker(operation_label, field, ok_status)
    {"integer": _integer_cases, "string": _string_cases, "boolean": _boolean_cases}[ftype](maker, field)
    return maker.cases


def _field_notes(schema):
    notes = []
    ignored = sorted(k for k in schema if k not in UNDERSTOOD_KEYWORDS)
    if ignored:
        notes.append("keywords present but not used for test generation: %s" % ", ".join(ignored))
    if schema.get("type") == "integer" and "minimum" not in schema and "maximum" not in schema \
            and "x-dynamic-maximum" not in schema:
        notes.append("no numeric boundary is declared, so no bva values were generated")
    if schema.get("x-enforced") is False:
        notes.append("x-enforced is false: the code does not check this constraint (see defect register)")
    return notes


# ---------------------------------------------------------------- public api

def generate_from_spec(spec, spec_label=None):
    """build the full structured report for every operation that has a json body."""
    operations = []
    for method, path, op in list_operations(spec):
        fields = request_fields(spec, op)
        if not fields:
            continue
        label = "%s %s" % (method, path)
        ok = success_status(op)
        out_fields, cases = [], []
        for f in fields:
            out_fields.append({
                "name": f["name"],
                "type": f["schema"].get("type"),
                "required": f["required"],
                "required_when": f["required_when"],
                "constraints": describe_constraints(f["schema"]),
                "notes": _field_notes(f["schema"]),
            })
            cases.extend(generate_field_cases(label, f, ok))
        operations.append({
            "operation": label,
            "operation_id": op.get("operationId"),
            "allowed_roles": op.get("x-allowed-roles"),
            "fields": out_fields,
            "cases": cases,
        })
    all_cases = [c for o in operations for c in o["cases"]]
    info = spec.get("info", {})
    return {
        "generator": {"name": "member2 ep/bva generator", "version": GENERATOR_VERSION},
        "spec": {"title": info.get("title"), "version": info.get("version"), "file": spec_label},
        "operations": operations,
        "summary": {
            "total_cases": len(all_cases),
            "by_technique": _count(all_cases, "technique"),
            "by_validity": _count(all_cases, "validity"),
            "by_field": _count(all_cases, "field"),
        },
    }


def _count(cases, key):
    out = {}
    for c in cases:
        out[c[key]] = out.get(c[key], 0) + 1
    return dict(sorted(out.items()))


def generate_from_file(path):
    return generate_from_spec(load_spec(path), spec_label=Path(path).name)


def select_cases(report, operation=None, field=None, technique=None, validity=None, enforced=None):
    """filter the cases of a report. every argument left as None matches everything."""
    picked = []
    for op in report["operations"]:
        if operation is not None and op["operation"] != operation:
            continue
        for c in op["cases"]:
            if field is not None and c["field"] != field:
                continue
            if technique is not None and c["technique"] != technique:
                continue
            if validity is not None and c["validity"] != validity:
                continue
            if enforced is not None and c["enforced"] != enforced:
                continue
            picked.append(c)
    return picked


def report_to_json(report, indent=2):
    return json.dumps(report, indent=indent, sort_keys=False, ensure_ascii=False) + "\n"


def write_report(report, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report_to_json(report), encoding="utf-8")
    return path
