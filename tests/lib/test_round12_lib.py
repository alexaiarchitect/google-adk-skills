"""Rules for sync round 12 (adk-python main efc7717bf, 2026-11-10): the
`tool_parameter_match` metric (CFG079, main after 2.14.0 only, `04ba41209`),
its catalog entry, and result files whose cases carry `session_details` and an
empty `user_id` (`f1b1f9d96`)."""

import json
from pathlib import Path

import pytest
from adk_skills.eval_config import (
    ARG_MATCHER_FIELDS,
    TOOL_PARAMETER_MATCH_SINCE,
    LoadedConfig,
    load_config,
    project_registers_arg_matcher,
    validate_config,
)
from adk_skills.evalset import key_style, normalize_keys
from adk_skills.metrics import DETERMINISTIC_METRICS, METRIC_CATALOG, suggest
from adk_skills.results import parse_result

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
GOOD = FIXTURES / "eval_configs/tool_parameter_match.json"
BAD = FIXTURES / "eval_configs/tool_parameter_match_bad.json"
# Any 2.14.x patch ("2.14.9"; 2.14.2 is no marker any more) lacks the metric. An
# unprobed runner is the 2.16 target, which registers it.
RELEASES = ["2.9.2", "2.13.0", "2.14.0", "2.14", "2.14.1", "2.14.9"]
NEWER = ["2.15.0", "2.15.1", "main", "2.16.0.dev1", None]


def _ids(findings, fid):
    return [f for f in findings if f.id == fid]


def _run(doc, version, agent_dir=None):
    return validate_config(
        LoadedConfig("cfg.json", doc), adk_version=version, agent_dir=agent_dir
    ).findings


def _tpm(criterion, version="main", agent_dir=None):
    return _ids(
        _run({"criteria": {"tool_parameter_match": criterion}}, version, agent_dir), "CFG079"
    )


# -- catalog ----------------------------------------------------------------------


def test_catalog_entry():
    spec = METRIC_CATALOG["tool_parameter_match"]
    assert spec.criterion_class == "ToolParameterMatchCriterion"
    assert spec.extra_fields == ("match_type", "args_matcher")
    assert spec.value_range == (0.0, 1.0) and spec.cost == "free"
    assert spec.reference_kind == "trajectory" and spec.reference_based
    assert not spec.user_sim_compatible and not spec.informational
    assert spec.since == TOOL_PARAMETER_MATCH_SINCE == "2.15.0"
    assert "04ba41209" in spec.when
    assert "tool_parameter_match" in DETERMINISTIC_METRICS
    assert suggest("tool_parameter_matches") == "tool_parameter_match"


def test_the_six_builtin_matchers():
    assert sorted(ARG_MATCHER_FIELDS) == sorted(
        ["exact", "casefold", "numeric", "contains", "ignore", "semantic"]
    )
    assert ARG_MATCHER_FIELDS["numeric"] == {"type", "tolerance"}


# -- CFG079: the severity matrix on both fixtures ------------------------------------


@pytest.mark.parametrize(
    "version, expected",
    [
        ("2.13.0", ["error"]),
        ("2.14.0", ["error"]),
        ("2.14.1", ["error"]),
        ("2.14.9", ["error"]),
        ("2.15.0", ["info"]),
        ("main", ["info"]),
        (None, ["info"]),
    ],
)
def test_good_fixture_matrix(version, expected):
    findings = validate_config(load_config(GOOD), adk_version=version).findings
    assert [f.severity for f in _ids(findings, "CFG079")] == expected
    assert not [f for f in findings if f.severity == "error" and f.id != "CFG079"]
    assert not _ids(findings, "CFG010") and not _ids(findings, "CFG016")


@pytest.mark.parametrize(
    "version, expected",
    [
        ("2.13.0", ["error"]),
        ("2.14.0", ["error"]),
        ("2.14.1", ["error"]),
        ("2.14.9", ["error"]),
        ("2.15.0", ["error"] * 3),
        ("main", ["error"] * 3),
        (None, ["error"] * 3),
    ],
)
def test_bad_fixture_matrix(version, expected):
    findings = validate_config(load_config(BAD), adk_version=version).findings
    assert [f.severity for f in _ids(findings, "CFG079")] == expected
    # A missing threshold stops EvalConfig itself from loading: that is CFG011.
    assert [f.severity for f in _ids(findings, "CFG011")] == ["error"]
    assert not _ids(findings, "CFG010")


def test_bad_fixture_locators_on_a_newer_runner():
    findings = _ids(validate_config(load_config(BAD), adk_version="2.15.0").findings, "CFG079")
    base = "criteria.tool_parameter_match"
    assert [f.locator for f in findings] == [
        f"{base}.match_type",
        f"{base}.args_matcher.default_matcher.type",
        f"{base}.args_matcher.per_arg_matchers.amount.tolerance",
    ]
    for finding in findings:
        assert "expects a criterion of type `ToolParameterMatchCriterion`" in finding.message
        assert "silently reads NOT_EVALUATED" in finding.message
        assert "v2.15.0" in finding.source and "04ba41209" in finding.source


@pytest.mark.parametrize("version", RELEASES)
def test_releases_through_2141_are_one_error(version):
    [finding] = _tpm({"threshold": 0.8, "match_type": "bogus"}, version)
    assert finding.severity == "error"
    assert "not registered on any released ADK through 2.14.1" in finding.message
    assert "`tool_parameter_match not found in registry.`" in finding.message
    assert "NOT_EVALUATED" in finding.message and "`04ba41209`" in finding.message
    assert "tool_trajectory_avg_score" in finding.fix and "upgrade to 2.15.0" in finding.fix
    assert f"runner {version}" in finding.message


@pytest.mark.parametrize("version", NEWER)
def test_newer_runners_check_the_criterion(version):
    assert [f.severity for f in _tpm({"threshold": 0.8, "match_type": "ANY_ORDER"}, version)] == []


@pytest.mark.parametrize("version", RELEASES + NEWER)
def test_cfg010_never_fires(version):
    for value in (0.8, {"threshold": 0.8}, {"threshold": 0.8, "match_type": "x"}):
        findings = _run({"criteria": {"tool_parameter_match": value}}, version)
        assert not _ids(findings, "CFG010")


def test_other_unknown_metrics_still_hit_cfg010():
    findings = _run({"criteria": {"tool_parameter_matches": 0.8}}, "main")
    [finding] = _ids(findings, "CFG010")
    assert "did you mean 'tool_parameter_match'" in finding.message
    assert not _ids(findings, "CFG079")


@pytest.mark.parametrize(
    "match_type", ["EXACT", "exact", "any-order", "Any_Order", " in order ", 0, 2]
)
def test_match_type_spellings(match_type):
    assert not [
        f for f in _tpm({"threshold": 1, "match_type": match_type}) if f.severity == "error"
    ]


@pytest.mark.parametrize("match_type", ["bogus", "INORDER", 3, True, -1, ["EXACT"]])
def test_bad_match_types(match_type):
    [finding] = _tpm({"threshold": 1, "match_type": match_type})
    assert finding.severity == "error" and finding.locator.endswith(".match_type")


@pytest.mark.parametrize(
    "criterion, locator",
    [
        (0.8, "criteria.tool_parameter_match"),
        ({"threshold": 0.8}, "criteria.tool_parameter_match"),
        ({"threshold": 0.8, "match_type": "in-order"}, "criteria.tool_parameter_match.match_type"),
        (
            normalize_keys({"threshold": 0.8, "matchType": 1}),
            "criteria.tool_parameter_match.match_type",
        ),
    ],
)
def test_in_order_is_an_info(criterion, locator):
    [finding] = _tpm(criterion)
    assert finding.severity == "info" and finding.locator == locator
    assert (
        "pairs calls by name alone, so a retried call is scored on its first attempt; "
        "use ANY_ORDER when retries are legitimate" in finding.message
    )


def test_camel_case_config_is_read():
    raw = {
        "criteria": {
            "tool_parameter_match": {
                "threshold": 0.8,
                "matchType": "ANY_ORDER",
                "argsMatcher": {
                    "defaultMatcher": {"type": "ignore"},
                    "perArgMatchers": {
                        "requestId": {"type": "numeric", "tolerance": -2},
                        "q": {"type": "semantic", "timeoutSeconds": 5},
                    },
                },
            }
        }
    }
    findings = _ids(_run(normalize_keys(raw), "main"), "CFG079")
    assert [(f.severity, f.locator) for f in findings] == [
        (
            "error",
            ("criteria.tool_parameter_match.args_matcher.per_arg_matchers.requestId.tolerance"),
        )
    ]


@pytest.mark.parametrize(
    "args_matcher, fragment",
    [
        ({"type": "casefold"}, "a matcher `type` goes under"),
        ({"per_arg": {}}, "does not take: per_arg"),
        (
            {"per_arg_matchers": {"x": {"type": "casefold", "tolerance": 1}}},
            "`tolerance` belongs to the `numeric` matcher",
        ),
        ({"per_arg_matchers": {"x": "exact"}}, "must be an object with a `type`"),
        ({"per_arg_matchers": {"x": {}}}, "matcher `type` null"),
        ({"per_arg_matchers": []}, "keyed by argument name"),
        ({"per_arg_matchers": {"x": {"type": "numeric", "tolerance": "1"}}}, "must be a number"),
        ({"default_matcher": {"type": "semantic", "timeout_seconds": 0}}, "must be a number > 0"),
        ("casefold", "`args_matcher` must be an object"),
    ],
)
def test_matcher_errors(args_matcher, fragment):
    errors = [
        f
        for f in _tpm({"threshold": 0.8, "match_type": "ANY_ORDER", "args_matcher": args_matcher})
        if f.severity == "error"
    ]
    assert len(errors) == 1, errors
    assert fragment in errors[0].message + " " + errors[0].fix


def test_valid_matchers_are_clean():
    criterion = {
        "threshold": 0.8,
        "match_type": "ANY_ORDER",
        "args_matcher": {
            "default_matcher": {"type": "exact"},
            "per_arg_matchers": {
                "city": {"type": "casefold"},
                "amount": {"type": "numeric", "tolerance": 0},
                "note": {"type": "contains"},
                "id": {"type": "ignore"},
                "intent": {
                    "type": "semantic",
                    "model": "gemini-flash-latest",
                    "criteria": "same meaning",
                    "timeout_seconds": 30,
                },
            },
        },
    }
    assert _tpm(criterion) == []


def test_allow_extra_args_is_an_info():
    [finding] = _tpm(
        {"threshold": 0.8, "match_type": "EXACT", "args_matcher": {"allow_extra_args": False}}
    )
    assert finding.severity == "info" and "does not affect this metric" in finding.message


def test_missing_threshold_is_cfg011_on_every_version():
    for version in RELEASES + NEWER:
        findings = _run({"criteria": {"tool_parameter_match": {"match_type": "EXACT"}}}, version)
        assert [f.severity for f in _ids(findings, "CFG011")] == ["error"]
        assert not [f for f in _ids(findings, "CFG079") if "threshold" in f.message]


def test_cfg016_flags_unknown_criterion_fields():
    findings = _run(
        {
            "criteria": {
                "tool_parameter_match": {
                    "threshold": 0.8,
                    "match_type": "EXACT",
                    "ignore_args": True,
                }
            }
        },
        "main",
    )
    [finding] = _ids(findings, "CFG016")
    assert "ignore_args" in finding.message


# -- register_arg_matcher downgrade -------------------------------------------------

CUSTOM = {
    "threshold": 0.8,
    "match_type": "ANY_ORDER",
    "args_matcher": {"per_arg_matchers": {"date": {"type": "iso_date"}}},
}


def _agent(tmp_path, source):
    agent = tmp_path / "claims_agent"
    agent.mkdir()
    (agent / "__init__.py").write_text("from . import agent\n")
    (agent / "agent.py").write_text("root_agent = None\n")
    if source is not None:
        (agent / "matchers.py").write_text(source)
    return agent


@pytest.mark.parametrize(
    "source",
    [
        (
            "from google.adk.tools.tool_args_matcher import register_arg_matcher\n"
            "@register_arg_matcher\nclass IsoDate: ...\n"
        ),
        "import google.adk.tools.tool_args_matcher as m\n@m.register_arg_matcher\nclass X: ...\n",
        "register_arg_matcher(IsoDate)\n",
    ],
)
def test_registered_custom_matcher_is_an_info(tmp_path, source):
    agent = _agent(tmp_path, source)
    assert project_registers_arg_matcher(agent)
    [finding] = _tpm(CUSTOM, agent_dir=agent)
    assert finding.severity == "info"
    assert finding.locator.endswith("per_arg_matchers.date.type")
    assert "register_arg_matcher" in finding.message and "iso_date" in finding.message


@pytest.mark.parametrize(
    "source",
    [
        None,
        "from google.adk.tools.tool_args_matcher import register_arg_matcher\n",
        "# register_arg_matcher is not called here\n",
    ],
)
def test_unregistered_custom_matcher_is_an_error(tmp_path, source):
    agent = _agent(tmp_path, source)
    [finding] = _tpm(CUSTOM, agent_dir=agent)
    assert finding.severity == "error"
    assert "no `register_arg_matcher` call was found" in finding.message


def test_no_agent_dir_means_error():
    [finding] = _tpm(CUSTOM)
    assert finding.severity == "error"


def test_registration_is_found_at_the_project_root(tmp_path):
    root = tmp_path / "proj"
    agent = root / "app"
    agent.mkdir(parents=True)
    (root / "pyproject.toml").write_text("[project]\nname='x'\n")
    (root / "matchers").mkdir()
    (root / "matchers" / "iso.py").write_text("register_arg_matcher(IsoDate)\n")
    (agent / "agent.py").write_text("root_agent = None\n")
    assert project_registers_arg_matcher(agent)


def test_virtualenvs_are_not_searched(tmp_path):
    agent = _agent(tmp_path, None)
    site = agent / ".venv" / "lib" / "site-packages" / "google" / "adk"
    site.mkdir(parents=True)
    (site / "x.py").write_text("@register_arg_matcher\nclass ExactArgMatcher: ...\n")
    assert not project_registers_arg_matcher(agent)


def test_releases_do_not_need_the_search(tmp_path):
    agent = _agent(tmp_path, "register_arg_matcher(X)\n")
    [finding] = _tpm(CUSTOM, "2.14.0", agent_dir=agent)
    assert finding.severity == "error" and "not registered on any released" in finding.message


# -- per_arg_matchers keys are the tool's own ----------------------------------------


def test_argument_names_are_not_snake_cased():
    doc = normalize_keys({"argsMatcher": {"perArgMatchers": {"requestId": {"type": "ignore"}}}})
    assert doc == {"args_matcher": {"per_arg_matchers": {"requestId": {"type": "ignore"}}}}


def test_snake_case_argument_names_do_not_count_as_snake_keys():
    assert key_style({"argsMatcher": {"perArgMatchers": {"request_id": {"type": "ignore"}}}}) == {
        "camel"
    }


# -- results: main-shaped files (f1b1f9d96) -------------------------------------------


def _main_shaped(source: Path, target: Path) -> Path:
    raw = json.loads(source.read_text())
    for index, case in enumerate(raw["eval_case_results"]):
        case["user_id"] = ""
        case["session_details"] = {
            "id": f"session-{index}",
            "app_name": "claims_agent",
            "user_id": "",
            "state": {"cost_centre": "eng"},
            "events": [],
            "last_update_time": 1730000000.5,
        }
    target.write_text(json.dumps(raw))
    return target


@pytest.mark.parametrize(
    "name",
    [
        "app_expense_claims_1730000000.evalset_result.json",
        "app_reliability_1730001000.evalset_result.json",
        "app_efficiency_1790000000.123456.evalset_result.json",
    ],
)
def test_session_details_and_empty_user_id_parse_unchanged(tmp_path, name):
    source = FIXTURES / "eval_history" / name
    shaped = _main_shaped(source, tmp_path / name)
    before, after = parse_result(source), parse_result(shaped)
    assert after.ok and after.error is None
    strip = lambda d: {k: v for k, v in d.items() if k != "path"}
    assert strip(after.summary()) == strip(before.summary())
    assert strip(after.to_dict()) == strip(before.to_dict())


def test_session_details_none_still_parses(tmp_path):
    source = FIXTURES / "eval_history/app_expense_claims_1730000000.evalset_result.json"
    raw = json.loads(source.read_text())
    for case in raw["eval_case_results"]:
        case["session_details"] = None
        case["user_id"] = None
    target = tmp_path / source.name
    target.write_text(json.dumps(raw))
    assert parse_result(target).summary()["cases"] == parse_result(source).summary()["cases"]
