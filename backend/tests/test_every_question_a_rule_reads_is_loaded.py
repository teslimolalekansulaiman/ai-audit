"""A question a rule reads is a question the context has to be loaded with.

The orchestrator built the rule context from a literal tuple of three question
keys, and a rule reading any other key read nothing - confirmed or not, with
no report that it had. The goods question sat behind a gate for the whole of
its existence that way, and the deductibility reading only reached the rules
once somebody noticed. So the list is declared once, beside the keys, and this
test reads every rule module for the keys it asks the context about and checks
each one against the list.
"""

import importlib
import inspect
import re
from pathlib import Path

import app.rules
from app.investigation import orchestrator
from app.investigation.questions import CONTEXT_QUESTION_KEYS

RULES = Path(app.rules.__file__).parent
#: ``ctx.reading(KEY, ...)`` and ``ctx.receipt_readings.get(KEY)``, where KEY is
#: a module-level name. A key passed in as a parameter is not followed: one call
#: site does that, and the key its callers pass is the receipt question, which
#: the list carries.
READS = re.compile(r"(?:ctx\.reading|receipt_readings\.get)\(\s*([A-Z][A-Z_]+)")


def _modules():
    root = RULES.parent.parent
    for path in sorted(RULES.rglob("*.py")):
        parts = path.relative_to(root).with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        yield path, importlib.import_module(".".join(parts))


class TestEveryQuestionARuleReadsIsLoaded:
    def test_the_orchestrator_loads_the_declared_list(self):
        assert "CONTEXT_QUESTION_KEYS" in inspect.getsource(orchestrator._receipt_readings)

    def test_every_key_a_rule_reads_is_on_it(self):
        found = 0
        for path, module in _modules():
            for match in READS.finditer(path.read_text(encoding="utf-8")):
                name = match.group(1)
                key = getattr(module, name)
                assert key in CONTEXT_QUESTION_KEYS, f"{path.name} reads {name} = {key!r}"
                found += 1
        assert found >= 5, "the scan found fewer reads than the rules are known to make"

    def test_the_list_holds_only_keys(self):
        assert all(isinstance(key, str) and key for key in CONTEXT_QUESTION_KEYS)
        assert len(set(CONTEXT_QUESTION_KEYS)) == len(CONTEXT_QUESTION_KEYS)
