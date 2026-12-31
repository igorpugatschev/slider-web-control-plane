from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SliderAutotestsIndex:
    mapping: dict

    @classmethod
    def load(cls, path: Path) -> "SliderAutotestsIndex":
        return cls(mapping=json.loads(path.read_text(encoding="utf-8")))

    def tests_for_domain(self, domain: str) -> list[str]:
        domain_tests = self.mapping.get("domain_tests", {})
        tests = self.mapping.get("tests", {})
        result = []

        for test_name in domain_tests.get(domain, []):
            test_info = tests.get(test_name, {})
            result.append(test_info.get("file", test_name))

        return sorted(dict.fromkeys(result))

    def endpoints_for_domain(self, domain: str) -> list[str]:
        endpoints = []
        for test_info in self.mapping.get("tests", {}).values():
            if test_info.get("domain") == domain:
                endpoints.extend(test_info.get("endpoints", []))
        return sorted(dict.fromkeys(endpoints))
