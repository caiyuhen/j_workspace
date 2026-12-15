"""eCRF 病种适配子包。

对外门面：``compose_disease_layer``（装配病种层）与 ``recognize``（病种识别），
以及模板库常量 ``DISEASES`` / ``MODULES`` / ``EDIT_CHECKS`` 与术语常量
``CODELISTS``，供服务层、API 与测试复用。
"""
from __future__ import annotations

from backend.modules.ecrf_design.disease.composer import (
    checks_for,
    compose_disease_layer,
    module_fields,
)
from backend.modules.ecrf_design.disease.recognizer import recognize
from backend.modules.ecrf_design.disease.templates import DISEASES, EDIT_CHECKS, MODULES
from backend.modules.ecrf_design.disease.terminology import (
    CODELISTS,
    resolve_codelist,
    validate_codelists,
)

__all__ = [
    "compose_disease_layer",
    "recognize",
    "checks_for",
    "module_fields",
    "DISEASES",
    "MODULES",
    "EDIT_CHECKS",
    "CODELISTS",
    "resolve_codelist",
    "validate_codelists",
]
