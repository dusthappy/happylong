"""happlylong 单元测试（unittest，零额外依赖）。

覆盖：ID/slug 生成、名字白名单校验、跨 Agent 会话身份/隔离/原子写入、
fail-closed 与未绑定入口契约、语言探测矩阵、双语 frontmatter 与模板结构、离线项目看板。
运行：python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import html
import importlib.util
import io
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("happlylong", ROOT / "happlylong.py")
hy = importlib.util.module_from_spec(_spec)
sys.modules["happlylong"] = hy
_spec.loader.exec_module(hy)


class TestIdsAndNames(unittest.TestCase):
    def test_title_to_slug_english(self):
        self.assertEqual(hy.title_to_slug("Album Share Card"), "album-share-card")

    def test_title_to_slug_fallback_for_non_latin(self):
        slug = hy.title_to_slug("相册分享卡片")
        self.assertTrue(slug.startswith("t") and slug[1:].isdigit())

    def test_compose_iter_id_shape(self):
        iter_id = hy.compose_iter_id("feat", "Some Title", "my-slug")
        self.assertRegex(iter_id, r"^\d{6}-feat-my-slug$")

    def test_project_name_whitelist(self):
        for bad in ("../pwn", "/tmp/pwn", "a/b", "..", "_x", "pwn\n", "中文名", ".hidden", ""):
            with self.assertRaises(hy.HyError, msg=bad):
                hy.validate_project_name(bad)
        hy.validate_project_name("myapp-01_X")

    def test_repo_and_iter_patterns(self):
        self.assertIsNone(hy.REPO_NAME_PATTERN.fullmatch("evil\n"))
        self.assertIsNone(hy.REPO_NAME_PATTERN.fullmatch("../evil"))
        self.assertIsNone(hy.ITER_ID_PATTERN.fullmatch("260903-feat-x\n"))
        self.assertIsNotNone(hy.ITER_ID_PATTERN.fullmatch("260903-feat-x"))


class TestIterationResolution(unittest.TestCase):
    """resolve_iteration 顺序：显式 project+id > 当前会话绑定。"""

    def test_order(self):
        session = {
            "active": True,
            "project": "projX",
            "iteration_id": "session-iteration",
        }

        class Explicit:
            project = "projY"
            iteration_id = "260901-feat-explicit"
        self.assertEqual(
            hy.resolve_iteration(Explicit(), session),
            ("projY", "260901-feat-explicit"),
        )

        class Current:
            project = None
            iteration_id = None
        self.assertEqual(
            hy.resolve_iteration(Current(), session),
            ("projX", "session-iteration"),
        )

        class SameProject:
            project = "projX"
            iteration_id = None
        self.assertEqual(
            hy.resolve_iteration(SameProject(), session),
            ("projX", "session-iteration"),
        )

        class OtherProject:
            project = "projY"
            iteration_id = None
        with self.assertRaises(hy.HyError):
            hy.resolve_iteration(OtherProject(), session)

        with self.assertRaises(hy.HyError):
            hy.resolve_iteration(Current(), {})


class TestSessionIsolation(unittest.TestCase):
    def setUp(self):
        self.original_override = hy.SESSION_ID_OVERRIDE
        hy.SESSION_ID_OVERRIDE = None

    def tearDown(self):
        hy.SESSION_ID_OVERRIDE = self.original_override

    def test_scope_precedence_portability_and_fail_closed(self):
        hy.SESSION_ID_OVERRIDE = "portable-a"
        cli_path, cli_source, cli_key = hy.resolve_session_scope({
            "HY_SESSION_ID": "env-other",
            "CURSOR_CONVERSATION_ID": "cursor-other",
            "CODEX_THREAD_ID": "codex-other",
        })
        hy.SESSION_ID_OVERRIDE = None
        env_path, env_source, env_key = hy.resolve_session_scope({
            "HY_SESSION_ID": "portable-a",
            "CURSOR_CONVERSATION_ID": "cursor-other",
            "CODEX_THREAD_ID": "codex-other",
        })
        cursor_path, cursor_source, _ = hy.resolve_session_scope({
            "CURSOR_CONVERSATION_ID": "cursor-a",
            "CODEX_THREAD_ID": "codex-a",
        })
        other_cursor_path, _, _ = hy.resolve_session_scope({
            "CURSOR_CONVERSATION_ID": "cursor-b",
        })
        codex_path, codex_source, _ = hy.resolve_session_scope({
            "CURSOR_CONVERSATION_ID": "   ",
            "CODEX_THREAD_ID": "codex-a",
        })
        other_path, _, _ = hy.resolve_session_scope({
            "CODEX_THREAD_ID": "codex-b",
        })

        self.assertEqual(cli_source, "--session-id")
        self.assertEqual(env_source, "HY_SESSION_ID")
        self.assertEqual(cursor_source, "CURSOR_CONVERSATION_ID")
        self.assertEqual(codex_source, "CODEX_THREAD_ID")
        self.assertEqual((cli_path, cli_key), (env_path, env_key))
        self.assertNotEqual(env_path, cursor_path)
        self.assertNotEqual(cursor_path, other_cursor_path)
        self.assertNotEqual(cursor_path, codex_path)
        self.assertNotEqual(codex_path, other_path)
        self.assertNotIn("portable-a", cli_path.name)
        self.assertNotIn("cursor-a", cursor_path.name)
        self.assertNotIn("codex-a", codex_path.name)
        with self.assertRaises(hy.MissingSessionIdentityError):
            hy.resolve_session_scope({})
        with self.assertRaises(hy.MissingSessionIdentityError):
            hy.resolve_session_scope({"CODEX_SESSION_ID": "unstable-run-id"})

    def test_session_id_validation(self):
        for bad in ("", "   ", "\nleading", "line\nbreak", "x" * (hy.SESSION_ID_MAX_LENGTH + 1)):
            with self.assertRaises(hy.HyError, msg=repr(bad)):
                hy.validate_session_id(bad)
        self.assertEqual(hy.validate_session_id("  agent:session-1  "), "agent:session-1")

    def test_session_show_reports_binding_fingerprint(self):
        original_root = hy.ROOT
        original_bindings_dir = hy.SESSION_BINDINGS_DIR
        original_override = hy.SESSION_ID_OVERRIDE
        try:
            with tempfile.TemporaryDirectory() as raw_root:
                test_root = pathlib.Path(raw_root)
                hy.ROOT = test_root
                hy.SESSION_BINDINGS_DIR = test_root / ".hy" / "session" / "bindings"
                hy.SESSION_ID_OVERRIDE = "main-line"
                out = io.StringIO()
                with contextlib.redirect_stdout(out), \
                        mock.patch.object(hy, "resolve_language", return_value="zh"):
                    rc = hy.cmd_session_show(argparse.Namespace())
                self.assertEqual(rc, 0, out.getvalue())
                data = hy.yaml.safe_load(out.getvalue())
                expected = hashlib.sha256(
                    hy.SESSION_HASH_NAMESPACE + b"main-line").hexdigest()[:8]
                self.assertEqual(data["session_scope"]["fingerprint"], expected)
                self.assertEqual(data["session_scope"]["source"], "--session-id")
                self.assertFalse(data["active"])
        finally:
            hy.ROOT = original_root
            hy.SESSION_BINDINGS_DIR = original_bindings_dir
            hy.SESSION_ID_OVERRIDE = original_override

    def test_bindings_do_not_clobber_between_threads(self):
        original_root = hy.ROOT
        original_bindings_dir = hy.SESSION_BINDINGS_DIR
        try:
            with tempfile.TemporaryDirectory() as raw_root:
                test_root = pathlib.Path(raw_root)
                hy.ROOT = test_root
                hy.SESSION_BINDINGS_DIR = test_root / ".hy" / "session" / "bindings"
                iter_id_a = "260904-feat-a"
                iter_id_b = "260904-fix-b"
                iter_a = test_root / "workspace" / "project-a" / "iterations" / iter_id_a
                iter_b = test_root / "workspace" / "project-b" / "iterations" / iter_id_b
                iter_a.mkdir(parents=True)
                iter_b.mkdir(parents=True)

                env_a = {
                    "CODEX_THREAD_ID": "thread-a",
                }
                env_b = {
                    "CODEX_THREAD_ID": "thread-b",
                }
                with mock.patch.dict(os.environ, env_a, clear=True):
                    hy.bind_session("project-a", iter_id_a, iter_a, "A", "test")
                with mock.patch.dict(os.environ, env_b, clear=True):
                    hy.bind_session("project-b", iter_id_b, iter_b, "B", "test")

                with mock.patch.dict(os.environ, env_a, clear=True):
                    self.assertEqual(hy.read_current_session()["project"], "project-a")
                with mock.patch.dict(os.environ, env_b, clear=True):
                    self.assertEqual(hy.read_current_session()["project"], "project-b")

                binding_files = list(hy.SESSION_BINDINGS_DIR.glob("*.yaml"))
                self.assertEqual(len(binding_files), 2)
                self.assertFalse(list(hy.SESSION_BINDINGS_DIR.glob("*.tmp")))
                for binding_file in binding_files:
                    binding = hy.read_yaml_file(binding_file)
                    self.assertEqual(binding["schema"], 3)
                    self.assertEqual(
                        binding["iteration_path"],
                        hy.canonical_iteration_path(binding["project"], binding["iteration_id"]),
                    )
        finally:
            hy.ROOT = original_root
            hy.SESSION_BINDINGS_DIR = original_bindings_dir

    def test_switch_preserves_a_workspace_scoped_previous_binding(self):
        original_root = hy.ROOT
        original_bindings_dir = hy.SESSION_BINDINGS_DIR
        try:
            with tempfile.TemporaryDirectory() as raw_root:
                test_root = pathlib.Path(raw_root)
                hy.ROOT = test_root
                hy.SESSION_BINDINGS_DIR = test_root / ".hy" / "session" / "bindings"
                first_id = "260904-feat-first"
                second_id = "260904-fix-second"
                first = test_root / "workspace" / "project-a" / "iterations" / first_id
                second = test_root / "workspace" / "project-b" / "iterations" / second_id
                first.mkdir(parents=True)
                second.mkdir(parents=True)
                with mock.patch.dict(os.environ, {"HY_SESSION_ID": "switching-session"}, clear=True):
                    hy.bind_session("project-a", first_id, first, "First", "test")
                    hy.bind_session("project-b", second_id, second, "Second", "test")
                    binding = hy.read_current_session()
                self.assertEqual(binding["project"], "project-b")
                self.assertEqual(binding["previous"], {
                    "project": "project-a",
                    "iteration_id": first_id,
                    "iteration_path": hy.canonical_iteration_path("project-a", first_id),
                    "title": "First",
                })
        finally:
            hy.ROOT = original_root
            hy.SESSION_BINDINGS_DIR = original_bindings_dir

    def test_binding_key_integrity_check(self):
        original_bindings_dir = hy.SESSION_BINDINGS_DIR
        try:
            with tempfile.TemporaryDirectory() as raw_root:
                hy.SESSION_BINDINGS_DIR = pathlib.Path(raw_root) / "bindings"
                with mock.patch.dict(os.environ, {"HY_SESSION_ID": "agent-a"}, clear=True):
                    binding_path = hy.current_session_path()
                    hy.write_yaml_file(binding_path, {"schema": 3, "session_key": "wrong"})
                    with self.assertRaises(hy.HyError):
                        hy.read_current_session()
        finally:
            hy.SESSION_BINDINGS_DIR = original_bindings_dir

    def test_binding_schema_fails_closed(self):
        original_bindings_dir = hy.SESSION_BINDINGS_DIR
        try:
            with tempfile.TemporaryDirectory() as raw_root:
                hy.SESSION_BINDINGS_DIR = pathlib.Path(raw_root) / "bindings"
                with mock.patch.dict(os.environ, {"HY_SESSION_ID": "agent-schema"}, clear=True):
                    binding_path, _, session_key = hy.resolve_session_scope()
                    hy.write_yaml_file(binding_path, {
                        "schema": hy.SESSION_BINDING_SCHEMA - 1,
                        "session_key": session_key,
                        "active": False,
                    })
                    with self.assertRaises(hy.HyError):
                        hy.read_current_session()
        finally:
            hy.SESSION_BINDINGS_DIR = original_bindings_dir

    def test_active_and_previous_bindings_require_one_workspace_project(self):
        original_bindings_dir = hy.SESSION_BINDINGS_DIR
        try:
            with tempfile.TemporaryDirectory() as raw_root:
                hy.SESSION_BINDINGS_DIR = pathlib.Path(raw_root) / "bindings"
                env = {"HY_SESSION_ID": "workspace-validation"}
                valid = {
                    "active": True,
                    "project": "project-a",
                    "iteration_id": "260904-feat-a",
                    "iteration_path": "workspace/project-a/iterations/260904-feat-a",
                }
                with mock.patch.dict(os.environ, env, clear=True):
                    with self.assertRaises(hy.HyError):
                        hy.write_current_session({
                            "active": True,
                            "iteration_id": "260904-feat-a",
                            "iteration_path": "workspace/project-a/iterations/260904-feat-a",
                        })
                    with self.assertRaises(hy.HyError):
                        hy.write_current_session({
                            **valid,
                            "iteration_path": "workspace/project-b/iterations/260904-feat-a",
                        })
                    with self.assertRaises(hy.HyError):
                        hy.write_current_session({
                            **valid,
                            "previous": {
                                "project": "project-b",
                                "iteration_id": "260904-fix-b",
                            },
                        })
                    self.assertFalse(hy.current_session_path().exists())
        finally:
            hy.SESSION_BINDINGS_DIR = original_bindings_dir

    def test_iter_new_requires_identity_before_project_mutation(self):
        args = argparse.Namespace(
            project="project-a",
            title="No identity",
            type="feat",
            slug=None,
            iteration_id=None,
        )
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(hy, "project_dir") as project_dir:
            with self.assertRaises(hy.MissingSessionIdentityError):
                hy.cmd_iter_new(args)
            project_dir.assert_not_called()

    def test_cli_override_is_scoped_and_missing_identity_exits_two(self):
        original_bindings_dir = hy.SESSION_BINDINGS_DIR
        try:
            with tempfile.TemporaryDirectory() as raw_root:
                hy.SESSION_BINDINGS_DIR = pathlib.Path(raw_root) / "bindings"
                output = io.StringIO()
                with mock.patch.dict(os.environ, {"HY_SESSION_ID": "environment-id"}, clear=True), \
                        contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    self.assertEqual(hy.main(["--session-id", "portable-id", "session", "clear"]), 0)
                portable_path, _, _ = hy.resolve_session_scope(
                    {"HY_SESSION_ID": "portable-id"}
                )
                environment_path, _, _ = hy.resolve_session_scope(
                    {"HY_SESSION_ID": "environment-id"}
                )
                self.assertTrue(portable_path.exists())
                self.assertFalse(environment_path.exists())
                self.assertIsNone(hy.SESSION_ID_OVERRIDE)

                with mock.patch.dict(os.environ, {}, clear=True), \
                        contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    self.assertEqual(hy.main(["session", "show"]), 2)
        finally:
            hy.SESSION_BINDINGS_DIR = original_bindings_dir

    def test_unbound_session_show_exposes_entry_gate_contract(self):
        original_bindings_dir = hy.SESSION_BINDINGS_DIR
        try:
            with tempfile.TemporaryDirectory() as raw_root:
                hy.SESSION_BINDINGS_DIR = pathlib.Path(raw_root) / "bindings"
                output = io.StringIO()
                with mock.patch.dict(os.environ, {"HY_SESSION_ID": "unbound-agent"}, clear=True), \
                        mock.patch.object(
                            hy,
                            "session_scope_label",
                            return_value=("HY_SESSION_ID", ".hy/session/bindings/test.yaml"),
                        ), contextlib.redirect_stdout(output):
                    self.assertEqual(hy.cmd_session_show(argparse.Namespace()), 0)
                status = hy.yaml.safe_load(output.getvalue())
                self.assertFalse(status["active"])
                self.assertEqual(status["entry_gate"]["policy"], hy.UNBOUND_SESSION_POLICY)
                self.assertEqual(
                    status["entry_gate"]["actions"],
                    list(hy.UNBOUND_SESSION_ACTIONS),
                )
                self.assertEqual(
                    status["entry_gate"]["explicit_new_iteration_signal"],
                    hy.EXPLICIT_NEW_ITERATION_SIGNAL,
                )
                self.assertEqual(status["entry_gate"]["workspace_root"], "workspace")
                self.assertEqual(
                    status["entry_gate"]["required_binding_fields"],
                    list(hy.SESSION_REQUIRED_ACTIVE_FIELDS),
                )
                self.assertEqual(status["session_scope"]["source"], "HY_SESSION_ID")
                self.assertEqual(
                    status["session_scope"]["binding_file"],
                    ".hy/session/bindings/test.yaml",
                )
        finally:
            hy.SESSION_BINDINGS_DIR = original_bindings_dir


class TestLanguageDetection(unittest.TestCase):
    _VARS = ("LC_ALL", "LC_CTYPE", "LANG", "LANGUAGE")

    def _with_env(self, env: dict) -> str:
        backup = {v: os.environ.get(v) for v in self._VARS}
        try:
            for v in self._VARS:
                os.environ.pop(v, None)
            os.environ.update(env)
            return hy.detect_language()
        finally:
            for v, val in backup.items():
                if val is None:
                    os.environ.pop(v, None)
                else:
                    os.environ[v] = val

    def test_matrix(self):
        self.assertEqual(self._with_env({"LC_ALL": "zh_CN.UTF-8"}), "zh")
        self.assertEqual(self._with_env({"LC_ALL": "en_US.UTF-8"}), "en")
        self.assertEqual(self._with_env({"LC_CTYPE": "C.UTF-8", "LANG": "zh_CN.UTF-8"}), "zh")
        self.assertEqual(self._with_env({"LC_CTYPE": "C.UTF-8", "LANG": "C.UTF-8"}), "en")
        self.assertEqual(self._with_env({}), "en")
        self.assertEqual(self._with_env({"LANGUAGE": "zh"}), "zh")

    def test_missing_yaml_error_does_not_recurse(self):
        installed_yaml = hy.yaml
        try:
            hy.yaml = None
            with self.assertRaises(hy.HyError):
                hy.validate_project_name("../invalid")
        finally:
            hy.yaml = installed_yaml


class TestI18nAssets(unittest.TestCase):
    def _frontmatter(self, path: pathlib.Path) -> dict:
        import yaml
        lines = path.read_text(encoding="utf-8").splitlines()
        end = lines.index("---", 1)
        return yaml.safe_load("\n".join(lines[1:end]))

    def test_all_skill_frontmatters_parse(self):
        skills = sorted((ROOT / ".hy" / "i18n").glob("*/skills/*/SKILL.md"))
        self.assertEqual(len(skills), len(hy.LANGUAGES) * len(hy.EXPECTED_SKILL_NAMES))
        for p in skills:
            data = self._frontmatter(p)
            self.assertIsInstance(data, dict, p)
            self.assertIn("name", data, p)
            self.assertIn("description", data, p)
            self.assertTrue(str(data["description"]).strip(), p)

    def test_agents_frontmatters_parse(self):
        for p in sorted((ROOT / ".hy" / "i18n").glob("*/AGENTS.md")):
            data = self._frontmatter(p)
            self.assertIn("description", data, p)

    def test_bilingual_template_parity(self):
        zh = sorted(q.relative_to(ROOT / ".hy/i18n/zh/templates").as_posix()
                    for q in (ROOT / ".hy/i18n/zh/templates").rglob("*.tpl"))
        en = sorted(q.relative_to(ROOT / ".hy/i18n/en/templates").as_posix()
                    for q in (ROOT / ".hy/i18n/en/templates").rglob("*.tpl"))
        self.assertEqual(zh, en)
        self.assertTrue(zh, "模板清单非空")

    def test_ui_en_covers_call_templates(self):
        import ast
        tree = ast.parse((ROOT / "happlylong.py").read_text(encoding="utf-8"))
        called = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "ui":
                if node.args and isinstance(node.args[0], ast.Constant):
                    called.add(node.args[0].value)
        missing = called - set(hy.UI_EN)
        self.assertFalse(missing, f"UI_EN 缺失模板: {sorted(missing)[:5]}")

    def test_session_protocol_config_matches_cli(self):
        import yaml
        config = yaml.safe_load((ROOT / ".hy" / "config.yaml").read_text(encoding="utf-8"))
        session = config["session"]
        self.assertEqual(config["schema"], 2)
        self.assertEqual(session["binding_schema"], hy.SESSION_BINDING_SCHEMA)
        self.assertEqual(session["identity_priority"], ["--session-id", *hy.SESSION_ID_ENV_VARS])
        self.assertEqual(session["portable_identity"], "HY_SESSION_ID")
        self.assertEqual(session["workspace_root"], hy.SESSION_WORKSPACE_ROOT)
        self.assertEqual(
            session["required_active_fields"],
            list(hy.SESSION_REQUIRED_ACTIVE_FIELDS),
        )
        self.assertEqual(
            session["hash_namespace"],
            hy.SESSION_HASH_NAMESPACE.removesuffix(b"\0").decode("ascii"),
        )
        self.assertTrue(session["fail_closed"])
        self.assertTrue(session["atomic_write"])
        self.assertTrue(session["single_writer_per_identity"])
        self.assertEqual(session["unbound_policy"], hy.UNBOUND_SESSION_POLICY)
        self.assertEqual(
            session["explicit_new_iteration_signal"],
            hy.EXPLICIT_NEW_ITERATION_SIGNAL,
        )


class TestReleaseChecks(unittest.TestCase):
    def test_private_name_source_accepts_plain_list_and_mapping_forms(self):
        with tempfile.TemporaryDirectory() as raw_root:
            source = pathlib.Path(raw_root) / "private-names.yaml"
            source.write_text(
                "# local only\nreal-alpha\n- real_beta\nreal-gamma → example\nreal-delta: sample\n",
                encoding="utf-8",
            )
            self.assertEqual(
                hy.private_name_patterns(source),
                ["real-alpha", "real_beta", "real-gamma", "real-delta"],
            )

    def test_no_git_fallback_inventory_contains_sources_not_install_artifacts(self):
        with mock.patch.object(hy.subprocess, "run", side_effect=FileNotFoundError("git unavailable")), \
                mock.patch.object(hy.shutil, "which", return_value=None):
            files = {path.relative_to(ROOT).as_posix() for path in hy.publish_layer_files()}
        for required in (
            ".gitattributes",
            ".hy/config.yaml",
            ".hy/opensource.md",
            ".hy/i18n/en/AGENTS.md",
            "tests/test_framework.py",
        ):
            self.assertIn(required, files)
        self.assertFalse(any(path.startswith(".agents/") for path in files))
        self.assertFalse(any(path.startswith(".hy/templates/") for path in files))

    def test_bilingual_readme_heading_structure_matches(self):
        zh = (ROOT / "README.md").read_text(encoding="utf-8")
        en = (ROOT / "README.en.md").read_text(encoding="utf-8")
        self.assertEqual(hy.markdown_heading_levels(zh), hy.markdown_heading_levels(en))
        self.assertTrue(hy.markdown_heading_levels(zh))

    def test_expected_skill_set_matches_both_languages(self):
        for lang in hy.LANGUAGES:
            actual = {
                path.parent.name
                for path in (ROOT / ".hy" / "i18n" / lang / "skills").glob("*/SKILL.md")
            }
            self.assertEqual(actual, hy.EXPECTED_SKILL_NAMES)


class TestDashboard(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="hy-dashboard-")
        self.addCleanup(directory.cleanup)
        self.root = pathlib.Path(directory.name)
        self.workspace = self.root / "workspace"
        self.registry = self.workspace / "_index.yaml"
        self.dashboard = self.workspace / "dashboard.html"
        hy_dir = self.root / ".hy"
        hy_dir.mkdir()
        shutil.copyfile(ROOT / ".hy/dashboard.html.tpl", hy_dir / "dashboard.html.tpl")
        self.session_dir = hy_dir / "session"
        framework = mock.patch.multiple(
            hy, ROOT=self.root, WORKSPACE_ROOT=self.workspace, WORKSPACE_INDEX=self.registry,
            HY_DIR=hy_dir, SESSION_DIR=self.session_dir, PREFS_FILE=self.session_dir / "prefs.yaml",
            SESSION_BINDINGS_DIR=self.session_dir / "bindings",
        )
        framework.start()
        self.addCleanup(framework.stop)

    def _project(self, project, repos=None):
        path = self.workspace / project / "profile.yaml"
        hy.write_yaml_file(path, {"project": project, "title": f"Project {project}", "repos": repos or {}})
        return path

    def _iteration(self, project, slug, title, status, smoke, updated=None):
        iteration_id = f"260918-feat-{slug}"
        path = self.workspace / project / "iterations" / iteration_id / "_index.yaml"
        record = {
            "id": iteration_id,
            "project": project,
            "title": title,
            "status": status,
            "stages": {"prd": "done", "dev": "in_progress" if status == "open" else "done", "smoke": smoke},
            "contract": "skipped",
        }
        if updated is not None:
            record["updated"] = updated
        hy.write_yaml_file(path, record)
        return path

    def _binding(self, name, project, bound, active=True):
        """A session binding as the session commands leave it: the flag sits beside the bound project."""
        hy.SESSION_BINDINGS_DIR.mkdir(parents=True, exist_ok=True)
        path = hy.SESSION_BINDINGS_DIR / f"{name}.yaml"
        hy.write_yaml_file(path, {
            "schema": 3,
            "session_source": "test",
            "session_key": name,
            "active": active,
            "project": project,
            "iteration_id": "260918-feat-initial",
            "iteration_path": f"workspace/{project}/iterations/260918-feat-initial",
            "title": "Initial",
            "last_command": "iter new",
            "last_command_at": bound,
        })
        return path

    def _run(self, *args):
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"LANG": "en_US.UTF-8"}, clear=True), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            result = hy.main(["dashboard", *args])
        return result, output.getvalue()

    def test_dashboard_creates_and_refreshes_one_snapshot_from_registered_projects(self):
        frontend_target = self.root / "private-frontend-path"
        alpha = self._project("alpha", {
            "alpha_front": {"role": "frontend", "target": str(frontend_target), "pending": True},
            "shared_api": {
                "role": "backend",
                "target": str(self.root / "private-backend-path"),
                "shared": True,
                "backend_apps": {"alpha_app": {"title": "Alpha API", "paths": ["api/alpha"]}},
            },
        })
        beta = self._project("beta")
        self._project("unregistered")
        hy.write_yaml_file(self.registry, {"projects": {"alpha": {}, "beta": {}}})
        title = '开放迭代 <b data-dashboard-example="fixture"> &'
        open_iteration = self._iteration("alpha", "initial", title, "open", "pending")
        done_iteration = self._iteration("beta", "initial", "Beta release", "done", "pass")
        abandoned_iteration = self._iteration("beta", "abandoned", "Beta experiment", "abandoned", "fail")
        source_paths = (self.registry, alpha, beta, open_iteration, done_iteration, abandoned_iteration)
        source_before = {path: path.read_bytes() for path in source_paths}

        self.assertFalse(self.dashboard.exists())
        with mock.patch.object(hy.webbrowser, "open") as browser_open:
            result, output = self._run()
            browser_open.assert_not_called()
        self.assertEqual(result, 0, output)
        page = self.dashboard.read_text(encoding="utf-8")
        for value in (
            "Project alpha", "Project beta", "alpha_front", "shared_api", "Alpha API", html.escape(title),
            "Beta release", "Beta experiment", 'data-value="open"', 'data-value="in_progress"',
            'data-value="abandoned"', 'data-value="pass"', 'data-value="fail"', 'data-value="skipped"',
        ):
            self.assertIn(value, page)
        self.assertNotIn("<b data-dashboard-example", page)
        self.assertNotIn("unregistered", page)
        self.assertNotIn(str(frontend_target), page)
        self.assertEqual({path: path.read_bytes() for path in source_paths}, source_before)

        self._iteration("alpha", "initial", "Alpha release", "done", "pass")
        result, output = self._run()
        self.assertEqual(result, 0, output)
        page = self.dashboard.read_text(encoding="utf-8")
        self.assertIn("Alpha release", page)
        self.assertNotIn(html.escape(title), page)
        self.assertEqual(list(self.workspace.rglob("*.html")), [self.dashboard])
        self.assertFalse(self.session_dir.exists())

    def test_dashboard_fullstack_repo_covers_frontend_and_backend(self):
        self._project("mono", {
            "mono_app": {
                "role": "fullstack", "target": str(self.root / "mono-app"),
                "fullstack_paths": {"frontend": ["apps/storefront", "apps/backoffice"], "backend": ["."]},
            },
        })
        self._project("mixed", {
            "mixed_app": {
                "role": "fullstack", "target": str(self.root / "mixed-app"),
                "fullstack_paths": {"frontend": ["apps/web"]},
            },
            "mixed_web": {"role": "frontend", "target": str(self.root / "mixed-web")},
        })
        hy.write_yaml_file(self.registry, {"projects": {"mono": {}, "mixed": {}}})

        result, output = self._run()
        self.assertEqual(result, 0, output)
        page = self.dashboard.read_text(encoding="utf-8")
        self.assertNotIn("None registered", page)
        self.assertEqual(page.count("Full stack (frontend and backend)"), 2)
        for repo in ("mono_app", "mixed_app", "mixed_web"):
            self.assertEqual(page.count(f"<code>{repo}</code>"), 1)
        self.assertEqual(page.count('class="repo-paths"'), 2)
        self.assertEqual(page.count("Directory not registered"), 1)
        self.assertRegex(
            page, r"(?s)<code>mono_app</code>.*?Frontend directories.*?apps/storefront.*?apps/backoffice"
            r".*?Backend directories.*?<code>\.</code>.*?</dl>",
        )
        self.assertRegex(
            page, r"(?s)<code>mixed_app</code>.*?Frontend directories.*?apps/web"
            r".*?Backend directories.*?Directory not registered.*?</dl>",
        )

    def test_profile_rejects_invalid_fullstack_directory_declarations(self):
        invalid = (
            ("frontend", {"frontend": ["apps/web"]}),
            ("fullstack", {}),
            ("fullstack", {"service": ["services/api"]}),
            ("fullstack", {"frontend": "apps/web"}),
            ("fullstack", {"frontend": []}),
            ("fullstack", {"frontend": [""]}),
            ("fullstack", {"frontend": ["/apps/web"]}),
            ("fullstack", {"frontend": ["C:/apps/web"]}),
            ("fullstack", {"frontend": ["apps/../outside"]}),
            ("fullstack", {"frontend": ["apps\\web"]}),
        )
        for role, paths in invalid:
            with self.subTest(role=role, paths=paths):
                self._project("mono", {
                    "mono_app": {"role": role, "target": str(self.root / "mono-app"), "fullstack_paths": paths},
                })
                with self.assertRaises(hy.HyError):
                    hy.read_profile("mono")

    def test_dashboard_opens_fixed_local_file_even_without_a_workspace_registry(self):
        with mock.patch.object(hy.webbrowser, "open", return_value=True) as browser_open:
            result, output = self._run("--open")
        self.assertEqual(result, 0, output)
        self.assertTrue(self.dashboard.is_file())
        self.assertFalse(self.registry.exists())
        browser_open.assert_called_once_with(self.dashboard.as_uri(), new=2)

    def test_dashboard_flags_unreadable_iteration_and_renders_healthy_rows(self):
        self._project("alpha")
        hy.write_yaml_file(self.registry, {"projects": {"alpha": {}}})
        self._iteration("alpha", "valid", "Healthy iteration", "open", "pending")
        invalid_path = self._iteration("alpha", "invalid", "Unreadable iteration", "open", "pending")
        invalid_path.write_text("stages: [", encoding="utf-8")

        result, output = self._run()
        self.assertEqual(result, 0, output)
        page = self.dashboard.read_text(encoding="utf-8")
        self.assertIn("Healthy iteration", page)
        self.assertIn(invalid_path.parent.name, page)
        self.assertEqual(invalid_path.read_text(encoding="utf-8"), "stages: [")

    def test_dashboard_keeps_previous_snapshot_when_workspace_registry_is_invalid(self):
        hy.write_yaml_file(self.registry, {"projects": {}})
        result, output = self._run()
        self.assertEqual(result, 0, output)
        previous = self.dashboard.read_bytes()
        self.registry.write_text("projects: [invalid]", encoding="utf-8")

        with mock.patch.object(hy.webbrowser, "open") as browser_open:
            result, output = self._run("--open")
            browser_open.assert_not_called()
        self.assertNotEqual(result, 0, output)
        self.assertEqual(self.dashboard.read_bytes(), previous)

    def test_dashboard_rejects_symlink_output_before_overwriting_or_opening(self):
        self.workspace.mkdir()
        outside = self.root / "elsewhere.html"
        outside.write_text("existing content", encoding="utf-8")
        self.dashboard.symlink_to(outside)

        with mock.patch.object(hy.webbrowser, "open") as browser_open:
            result, output = self._run("--open")
            browser_open.assert_not_called()
        self.assertNotEqual(result, 0, output)
        self.assertTrue(self.dashboard.is_symlink())
        self.assertEqual(outside.read_text(encoding="utf-8"), "existing content")

    def test_dashboard_timestamp_reads_both_ways_of_writing_the_zone(self):
        zone = timezone(timedelta(hours=8))
        written = datetime(2026, 12, 10, 15, 23, 39, tzinfo=zone)
        self.assertEqual(hy.dashboard_timestamp(written), written)
        for text in ("2026-12-10T15:23:39+0800", "2026-12-10T15:23:39+08:00", " 2026-12-10 15:23:39+0800 "):
            self.assertEqual(hy.dashboard_timestamp(text), written, text)
        local = datetime.now().astimezone().tzinfo
        self.assertEqual(hy.dashboard_timestamp("2026-12-10"), datetime(2026, 12, 10, tzinfo=local))
        naive = hy.dashboard_timestamp("2026-12-10 15:23")
        self.assertEqual((naive.replace(tzinfo=None), naive.tzinfo), (datetime(2026, 12, 10, 15, 23), local))
        for unreadable in (None, "", "  ", "soon", "2026-13-45", 20261210, date(2026, 12, 10)):
            self.assertIsNone(hy.dashboard_timestamp(unreadable), unreadable)

    def test_dashboard_directory_orders_by_last_session_and_carries_the_sort_keys(self):
        zone = timezone(timedelta(hours=8))
        names = ("alpha", "beta", "gamma", "delta", "epsilon", "zeta")
        for name in names:
            self._project(name)
        hy.write_yaml_file(self.registry, {"projects": {name: {} for name in names}})
        # Iteration metadata carries a parsed timestamp; session bindings carry the text local_timestamp() writes.
        alpha = self._iteration("alpha", "initial", "Alpha first", "open", "pending",
                                updated=datetime(2026, 9, 10, 10, 0, tzinfo=zone))
        self._iteration("beta", "first", "Beta first", "done", "pass")
        self._iteration("beta", "second", "Beta second", "done", "pass")
        gamma = self._iteration("gamma", "initial", "Gamma first", "open", "pending",
                                updated="2026-09-20T18:45:12+08:00")
        self._iteration("delta", "initial", "Delta first", "open", "pending")
        bindings = [
            self._binding("alpha", "alpha", "2026-09-05T08:00:00+0800"),
            self._binding("beta", "beta", "2026-09-12T09:30:00+0800"),
            self._binding("gamma", "gamma", "2026-09-01T08:00:00+0800"),
            # A session that has let go of its binding dates nothing, however recent that was.
            self._binding("zeta", "zeta", "2026-12-01T00:00:00+0800", active=False),
        ]
        sources_before = {path: path.read_bytes() for path in (alpha, gamma, *bindings)}

        result, output = self._run()
        self.assertEqual(result, 0, output)
        page = self.dashboard.read_text(encoding="utf-8")
        directory = page.split("<ul>", 1)[1].split("</ul>", 1)[0]
        items = re.findall(r"<li .*?</li>", directory)
        order = [re.search(r'href="#project-([a-z]+)"', item).group(1) for item in items]
        self.assertEqual(order, ["gamma", "beta", "alpha", "delta", "epsilon", "zeta"])
        counts = dict(zip(order, (int(re.search(r'data-iterations="(\d+)"', item).group(1)) for item in items)))
        self.assertEqual(counts, {"gamma": 1, "beta": 2, "alpha": 1, "delta": 1, "epsilon": 0, "zeta": 0})
        # gamma is dated by its iteration, beta by its session, alpha by its iteration again: always the later one.
        for project, moment in zip(order, (datetime(2026, 9, 20, 18, 45, 12, tzinfo=zone),
                                           datetime(2026, 9, 12, 9, 30, tzinfo=zone),
                                           datetime(2026, 9, 10, 10, 0, tzinfo=zone))):
            item = items[order.index(project)]
            self.assertIn(f'data-session="{int(moment.timestamp())}"', item)
            stamp = re.search(r'<time class="session" datetime="([^"]+)"', item).group(1)
            self.assertEqual(datetime.fromisoformat(stamp), moment)
            self.assertIn(">" + moment.astimezone().strftime("%Y-%m-%d %H:%M") + "</time>", item)
        for project in ("delta", "epsilon", "zeta"):
            item = items[order.index(project)]
            self.assertIn('data-session=""', item)
            self.assertIn('<span class="session none" title="Last session:', item)
            self.assertIn(">No session recorded</span>", item)
        # Only the directory is reordered; the sections keep the registry order.
        sections = re.findall(r'<section class="project" id="project-([a-z]+)"', page)
        self.assertEqual(sections, ["alpha", "beta", "delta", "epsilon", "gamma", "zeta"])
        self.assertRegex(
            page, r'<label class="sort" id="sort-field" hidden>Sort by\s*<select id="sort">'
            r'\s*<option value="session" selected>Last session</option>'
            r'\s*<option value="iterations">Iteration count</option>\s*</select>\s*</label>',
        )
        template = (ROOT / ".hy/dashboard.html.tpl").read_text(encoding="utf-8")
        for contract in ("dataset.session", "dataset.iterations", 'id="sort"', 'id="sort-field"'):
            self.assertIn(contract, template)
        self.assertNotIn('<details class="notices">', page)
        self.assertIn("with 0 data notices", output)
        self.assertEqual({path: path.read_bytes() for path in (alpha, gamma, *bindings)}, sources_before)
        self.assertEqual(sorted(path.name for path in hy.SESSION_BINDINGS_DIR.iterdir()),
                         [f"{path.stem}.yaml" for path in bindings])

    def test_dashboard_skips_unreadable_bindings_and_says_so(self):
        self._project("alpha")
        hy.write_yaml_file(self.registry, {"projects": {"alpha": {}}})
        self._binding("alpha", "alpha", "2026-09-12T09:30:00+0800")
        broken = hy.SESSION_BINDINGS_DIR / "broken.yaml"
        broken.write_text("active: [", encoding="utf-8")
        outside = self.root / "elsewhere" / "late.yaml"
        outside.parent.mkdir()
        outside.write_text("active: true\nproject: alpha\nlast_command_at: 2026-12-01T00:00:00+0800\n",
                           encoding="utf-8")
        linked = hy.SESSION_BINDINGS_DIR / "linked.yaml"
        linked.symlink_to(outside)

        result, output = self._run()
        self.assertEqual(result, 0, output)
        self.assertIn("with 2 data notices", output)
        page = self.dashboard.read_text(encoding="utf-8")
        self.assertIn('<details class="notices"><summary>Data notices (2)</summary>', page)
        for name in ("broken", "linked"):
            self.assertIn(f"A session binding could not be read and was skipped: "
                          f".hy/session/bindings/{name}.yaml", page)
        # The project keeps the time from the binding that could be read, and not the linked one.
        item = re.search(r"<li data-session=\"(\d+)\" data-iterations=\"0\">", page)
        self.assertEqual(datetime.fromtimestamp(int(item.group(1)), timezone(timedelta(hours=8))),
                         datetime(2026, 9, 12, 9, 30, tzinfo=timezone(timedelta(hours=8))))
        self.assertEqual(broken.read_text(encoding="utf-8"), "active: [")
        self.assertTrue(linked.is_symlink())
        self.assertEqual(outside.read_text(encoding="utf-8"),
                         "active: true\nproject: alpha\nlast_command_at: 2026-12-01T00:00:00+0800\n")

    def _repo(self, name, state):
        """A repository target in the given Git state: a .git directory, a worktree-style .git file, plain, or absent."""
        target = self.root / name
        if state != "missing":
            target.mkdir(parents=True)
            if state == "worktree":
                (target / ".git").write_text("gitdir: ../.git/worktrees/feature\n", encoding="utf-8")
            elif state == "git":
                (target / ".git").mkdir()
        return target

    def test_dashboard_repo_git_looks_only_for_a_git_entry_in_the_target(self):
        for state in ("git", "worktree"):
            target = self._repo(f"repo-{state}", state)
            with self.subTest(state=state):
                self.assertTrue(hy.dashboard_repo_git({"target": str(target)}))
        plain = self._repo("repo-plain", "plain")
        self.assertFalse(hy.dashboard_repo_git({"target": str(plain)}))
        self.assertFalse(hy.dashboard_repo_git({"target": str(self.root / "repo-missing")}))
        # A profile target may itself be a link to where the repository really lives.
        linked = self.root / "repo-link"
        linked.symlink_to(self._repo("repo-real", "git"), target_is_directory=True)
        self.assertTrue(hy.dashboard_repo_git({"target": str(linked)}))
        broken = self.root / "repo-broken"
        broken.symlink_to(self.root / "repo-nowhere", target_is_directory=True)
        self.assertFalse(hy.dashboard_repo_git({"target": str(broken)}))
        self.assertFalse(hy.dashboard_repo_git({"target": "repo\u0000bad"}))

    def test_dashboard_marks_git_projects_in_the_directory_and_headers(self):
        targets = {
            "tracked_web": self._repo("tracked-web", "git"),
            "tracked_api": self._repo("tracked-api", "worktree"),
            "shared_api": self._repo("shared-api", "git"),
            "partial_web": self._repo("partial-web", "plain"),
            "plain_web": self._repo("plain-web", "plain"),
        }

        def listing():
            return {path.relative_to(self.root).as_posix(): (path.is_dir(), path.read_bytes() if path.is_file() else None)
                    for target in targets.values() for path in target.rglob("*")}

        before = listing()
        self._project("tracked", {
            "tracked_web": {"role": "frontend", "target": str(targets["tracked_web"])},
            "tracked_api": {"role": "backend", "target": str(targets["tracked_api"])},
        })
        self._project("partial", {
            "partial_web": {"role": "frontend", "target": str(targets["partial_web"]), "pending": True},
            "shared_api": {"role": "backend", "target": str(targets["shared_api"]), "shared": True},
        })
        self._project("plain", {"plain_web": {"role": "frontend", "target": str(targets["plain_web"])}})
        self._project("bare")
        self._project("unprofiled")
        (self.workspace / "unprofiled" / "profile.yaml").unlink()
        names = ("tracked", "partial", "plain", "bare", "unprofiled")
        hy.write_yaml_file(self.registry, {"projects": {name: {} for name in names}})

        result, output = self._run()
        self.assertEqual(result, 0, output)
        page = self.dashboard.read_text(encoding="utf-8")
        directory = page.split("<ul>", 1)[1].split("</ul>", 1)[0]
        items = {re.search(r'href="#project-([a-z]+)"', item).group(1): item
                 for item in re.findall(r"<li .*?</li>", directory)}
        # The directory icon follows the project name: solid when every repository is under Git, hollow otherwise.
        self.assertRegex(items["tracked"], r'<span>Project tracked<svg class="git" viewBox="0 0 16 16" role="img"')
        self.assertRegex(
            items["partial"], r'<span>Project partial<svg class="git partial" .*?<title>'
            r'Git: 1 of 2 repositories are under version control \(shared_api\); not under Git: partial_web</title>',
        )
        for name in ("plain", "bare", "unprofiled"):
            self.assertNotIn('class="git', items[name], name)
        # The header repeats the mark after the name, with the share spelled out when only some repositories count.
        self.assertRegex(
            page, r'<header><h2 id="title-tracked">Project tracked</h2>'
            r'<span class="git-mark"><svg class="git" viewBox="0 0 16 16" role="img" focusable="false">'
            r'<title>Git: every repository is under version control</title>.*?</svg>Git</span><code>tracked</code></header>',
        )
        self.assertRegex(
            page, r'<header><h2 id="title-partial">Project partial</h2>'
            r'<span class="git-mark partial"><svg class="git partial" .*?'
            r'<title>Git: 1 of 2 repositories are under version control \(shared_api\); not under Git: partial_web</title>'
            r'.*?</svg>Git 1/2</span><code>partial</code></header>',
        )
        self.assertIn('<header><h2 id="title-plain">Project plain</h2><code>plain</code></header>', page)
        # Inside a project each repository carries the icon on its own, so a partial project can be read repo by repo.
        for repo in ("tracked_web", "tracked_api", "shared_api"):
            self.assertRegex(page, rf'<code>{repo}</code><svg class="git" .*?<title>Under Git</title>')
        self.assertRegex(page, r'<code>partial_web</code><span class="repo-tag">')
        self.assertIn('<code>plain_web</code></li>', page)
        self.assertEqual(page.count('<svg class="git"'), 5)
        self.assertEqual(page.count('<svg class="git partial"'), 2)
        for contract in (".git {", ".git.partial circle", ".git-mark.partial"):
            self.assertIn(contract, (ROOT / ".hy/dashboard.html.tpl").read_text(encoding="utf-8"))
        # Where a repository lives stays off the page, and looking for .git writes nothing there.
        self.assertNotIn(str(self.root), page)
        self.assertEqual(listing(), before)
        self.assertFalse(self.session_dir.exists())
        self.assertIn("with 1 data notices", output)


class TestAuditReleaseFixes(unittest.TestCase):
    """2026-09-05 GitHub 上架审计 P0/P1 修复回归。

    覆盖：迭代 ID 路径穿越（P0）、模板 YAML 注入、link add 事务顺序、
    pending 计数、链接诊断假健康、损坏偏好 YAML、凭据扫描与必需发布文件断言。
    """

    SANDBOX_GLOBALS = (
        "ROOT", "WORKSPACE_ROOT", "WORKSPACE_INDEX", "HY_DIR", "I18N_DIR",
        "SESSION_DIR", "SESSION_BINDINGS_DIR", "PREFS_FILE",
    )

    def setUp(self):
        self.original = {name: getattr(hy, name) for name in self.SANDBOX_GLOBALS}
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="hy-audit-fix-"))
        hy.ROOT = self.tmp
        hy.WORKSPACE_ROOT = self.tmp / "workspace"
        hy.WORKSPACE_INDEX = self.tmp / "workspace" / "_index.yaml"
        hy.HY_DIR = self.tmp / ".hy"
        hy.I18N_DIR = self.original["I18N_DIR"]  # 只读复用真实双语模板
        hy.SESSION_DIR = self.tmp / ".hy" / "session"
        hy.SESSION_BINDINGS_DIR = self.tmp / ".hy" / "session" / "bindings"
        hy.PREFS_FILE = self.tmp / ".hy" / "session" / "prefs.yaml"

    def tearDown(self):
        for name, value in self.original.items():
            setattr(hy, name, value)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, fn, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = fn(*args)
        return rc, out.getvalue()

    def _project(self, name="demo"):
        rc, out = self._run(hy.cmd_project_new, argparse.Namespace(name=name, title="Demo", description=""))
        self.assertEqual(rc, 0, out)

    def _prototype_doctor(self, fix=False):
        hy.SESSION_BINDINGS_DIR.mkdir(parents=True, exist_ok=True)
        (hy.ROOT / ".agents/skills").mkdir(parents=True, exist_ok=True)
        local_templates = hy.HY_DIR / "templates"
        shutil.copytree(hy.template_root(), local_templates, dirs_exist_ok=True)
        with mock.patch.dict(os.environ, {"HY_SESSION_ID": "prototype-unit-test"}, clear=True), \
                mock.patch.object(hy, "template_root", return_value=local_templates):
            return self._run(hy.cmd_doctor, argparse.Namespace(fix=fix))

    def test_new_project_has_planned_prototype_without_changing_session(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self._project()
            rc, output = self._run(hy.main, ["prototype", "show", "demo"])
        self.assertEqual(rc, 0, output)
        data = hy.yaml.safe_load(output)
        self.assertEqual(data["path"], str(hy.WORKSPACE_ROOT / "demo/prototype"))
        self.assertEqual(data["status"], "planned")
        self.assertEqual(data["preview_mode"], "file")
        self.assertEqual(data["entry_uri"], (hy.prototype_dir("demo") / "index.html").as_uri())
        self.assertFalse(data["entry_exists"])
        self.assertEqual(data["source_iterations"], [])
        self.assertTrue((hy.prototype_dir("demo") / "README.md").is_file())
        self.assertFalse(hy.SESSION_BINDINGS_DIR.exists())
        self.assertEqual(list((hy.WORKSPACE_ROOT / "demo/iterations").iterdir()), [])

    def test_prototype_init_migrates_legacy_project_and_preserves_content(self):
        self._project()
        directory = hy.prototype_dir("demo")
        directory.rename(directory.with_name("prototype-before"))
        directory.mkdir()
        index = directory / "index.html"
        index.write_text("<h1>Existing design</h1>", encoding="utf-8")
        readme = directory / "README.md"
        readme.write_text("Project-authored notes", encoding="utf-8")
        before = {path: path.read_bytes() for path in (index, readme)}
        rc, output = self._run(hy.main, ["prototype", "init", "demo"])
        self.assertEqual(rc, 0, output)
        manifest = directory / "_index.yaml"
        before[manifest] = manifest.read_bytes()
        rc, output = self._run(hy.main, ["prototype", "init", "demo"])
        self.assertEqual(rc, 0, output)
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertEqual(hy.read_prototype("demo")["status"], "planned")

    def test_prototype_manifest_validation_precedes_any_repairs(self):
        self._project()
        directory = hy.prototype_dir("demo")
        manifest = directory / "_index.yaml"
        readme = directory / "README.md"
        readme.rename(directory / "README.before.md")
        original = manifest.read_bytes()
        for invalid in (b"", b"[]", b"project: other\n", b"&a {schema: *a}"):
            manifest.write_bytes(invalid)
            rc, output = self._run(hy.main, ["prototype", "init", "demo"])
            self.assertEqual(rc, 2, output)
            self.assertEqual(manifest.read_bytes(), invalid)
            self.assertFalse(readme.exists())
        manifest.write_bytes(original)
        self.assertEqual(self._run(hy.main, ["prototype", "init", "demo"])[0], 0)
        self.assertEqual(manifest.read_bytes(), original)
        self.assertTrue(readme.is_file())

    def test_prototype_entry_rejects_escape_and_directory_paths(self):
        self._project()
        manifest = hy.prototype_dir("demo") / "_index.yaml"
        data = hy.read_prototype("demo")
        for bad in ("../profile.yaml", "/tmp/outside.html", "C:\\outside.html", "ui/../../outside",
                    "ui//index.html", "./index.html", "ui\\index.html", "index.html\n", "", None,
                    "index.js", "index.svg", "index", "index.html#learn", "https://example.com/index.html"):
            hy.write_yaml_file(manifest, {**data, "entry": bad})
            with self.assertRaises(hy.HyError, msg=repr(bad)):
                hy.read_prototype("demo")
        (manifest.parent / "ui").mkdir()
        hy.write_yaml_file(manifest, {**data, "entry": "ui"})
        with self.assertRaises(hy.HyError):
            hy.read_prototype("demo")

    def test_prototype_preview_mode_defaults_for_legacy_manifests_without_rewriting(self):
        self._project()
        manifest = hy.prototype_dir("demo") / "_index.yaml"
        data = hy.read_prototype("demo")
        data.pop("preview_mode")
        hy.write_yaml_file(manifest, data)
        before = manifest.read_bytes()
        self.assertEqual(hy.read_prototype("demo")["preview_mode"], "file")
        self.assertEqual(manifest.read_bytes(), before)
        for invalid in ("http", "server", "file://", "", None, False, [], {}):
            with self.subTest(preview_mode=invalid):
                hy.write_yaml_file(manifest, {**data, "preview_mode": invalid})
                rc, output = self._run(hy.main, ["prototype", "show", "demo"])
                self.assertEqual(rc, 2, output)
                self.assertIn("preview_mode", output)

    def test_prototype_preview_requires_an_existing_html_entry_before_opening(self):
        self._project()
        with mock.patch.object(hy.webbrowser, "open") as browser_open:
            for extra in ([], ["--open"]):
                rc, output = self._run(hy.main, ["prototype", "preview", "demo", *extra])
                self.assertEqual(rc, 2, output)
                self.assertIn("index.html", output)
            browser_open.assert_not_called()

    def test_prototype_preview_is_read_only_and_cwd_independent_with_encoded_uri(self):
        self._project()
        directory = hy.prototype_dir("demo")
        entry = directory / "界面 空格" / "阅读 #1%.HTML"
        entry.parent.mkdir()
        entry.write_text("<!doctype html><title>Local demo</title>", encoding="utf-8")
        manifest = directory / "_index.yaml"
        source = "261015-feat-sample"
        source_path = hy.iteration_dir("demo", source)
        source_path.mkdir()
        hy.write_yaml_file(source_path / "_index.yaml", {
            "id": source, "project": "demo", "stages": {"prd": "done", "dev": "pending", "smoke": "pending"},
        })
        hy.write_yaml_file(manifest, {
            **hy.read_prototype("demo"), "entry": entry.relative_to(directory).as_posix(),
            "status": "ready", "source_iterations": [source],
        })
        before = {path: path.read_bytes() for path in self.tmp.rglob("*") if path.is_file()}
        original_cwd = pathlib.Path.cwd()
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(hy.webbrowser, "open") as browser_open:
            try:
                os.chdir(self.tmp.parent)
                rc, output = self._run(hy.main, ["prototype", "preview", "demo"])
            finally:
                os.chdir(original_cwd)
            browser_open.assert_not_called()
        self.assertEqual(rc, 0, output)
        data = hy.yaml.safe_load(output)
        self.assertEqual(data["entry_path"], str(entry))
        self.assertEqual(data["entry_uri"], entry.as_uri())
        self.assertIn("%20", data["entry_uri"])
        self.assertIn("%23", data["entry_uri"])
        self.assertIn("%25", data["entry_uri"])
        self.assertNotIn("阅读", data["entry_uri"])
        self.assertEqual(data["preview_mode"], "file")
        self.assertFalse(data["open_requested"])
        self.assertFalse(data["browser_accepted"])
        self.assertFalse(hy.SESSION_BINDINGS_DIR.exists())
        self.assertEqual({path: path.read_bytes() for path in self.tmp.rglob("*") if path.is_file()}, before)

    def test_prototype_preview_opens_only_local_html_and_reports_browser_acceptance(self):
        self._project()
        directory = hy.prototype_dir("demo")
        entry = directory / "index.htm"
        entry.write_text("<!doctype html><title>Local demo</title>", encoding="utf-8")
        manifest = directory / "_index.yaml"
        hy.write_yaml_file(manifest, {**hy.read_prototype("demo"), "entry": "index.htm"})
        before = manifest.read_bytes()
        with mock.patch.object(hy.webbrowser, "open", return_value=True) as browser_open:
            rc, output = self._run(hy.main, ["prototype", "preview", "demo", "--open"])
        self.assertEqual(rc, 0, output)
        browser_open.assert_called_once_with(entry.as_uri(), new=2)
        data = hy.yaml.safe_load(output)
        self.assertTrue(data["open_requested"])
        self.assertTrue(data["browser_accepted"])
        self.assertEqual(manifest.read_bytes(), before)

    def test_prototype_preview_browser_failures_provide_manual_file_uri(self):
        self._project()
        entry = hy.prototype_dir("demo") / "index.html"
        entry.write_text("<!doctype html><title>Local demo</title>", encoding="utf-8")
        for result in (False, hy.webbrowser.Error("browser unavailable"), OSError("launch failed")):
            with self.subTest(result=result):
                kwargs = {"side_effect": result} if isinstance(result, Exception) else {"return_value": result}
                with mock.patch.object(hy.webbrowser, "open", **kwargs):
                    rc, output = self._run(hy.main, ["prototype", "preview", "demo", "--open"])
                self.assertEqual(rc, 2, output)
                self.assertIn(entry.as_uri(), output)
                self.assertNotIn("Traceback", output)

    def test_prototype_preview_refuses_symlink_entry_before_browser_dispatch(self):
        self._project()
        entry = hy.prototype_dir("demo") / "index.html"
        outside = self.tmp / "outside.html"
        outside.write_text("<h1>Outside</h1>", encoding="utf-8")
        entry.symlink_to(outside)
        with mock.patch.object(hy.webbrowser, "open") as browser_open:
            rc, output = self._run(hy.main, ["prototype", "preview", "demo", "--open"])
        self.assertEqual(rc, 2, output)
        browser_open.assert_not_called()
        self.assertEqual(outside.read_text(encoding="utf-8"), "<h1>Outside</h1>")

    def test_prototype_symlink_directory_manifest_readme_and_entry_rejected(self):
        self._project()
        directory = hy.prototype_dir("demo")
        outside = self.tmp / "outside-prototype"
        outside.mkdir()
        victim = outside / "index.html"
        victim.write_text("untouched", encoding="utf-8")
        for name in ("_index.yaml", "README.md"):
            target = directory / name
            target.rename(directory / (name + ".before"))
            target.symlink_to(victim)
            with self.assertRaises(hy.HyError):
                hy.ensure_prototype_scaffold("demo", "Demo")
            target.unlink()
            (directory / (name + ".before")).rename(target)
        (directory / "index.html").symlink_to(victim)
        with self.assertRaises(hy.HyError):
            hy.read_prototype("demo")
        (directory / "index.html").unlink()
        (directory / "ui").symlink_to(outside, target_is_directory=True)
        manifest = directory / "_index.yaml"
        data = hy.read_prototype("demo")
        hy.write_yaml_file(manifest, {**data, "entry": "ui/index.html"})
        with self.assertRaises(hy.HyError):
            hy.read_prototype("demo")
        directory.rename(directory.with_name("prototype-before"))
        directory.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(hy.HyError):
            hy.ensure_prototype_scaffold("demo", "Demo")
        self.assertEqual(victim.read_text(encoding="utf-8"), "untouched")

    def test_prototype_draft_and_ready_require_entry_and_valid_source_iterations(self):
        self._project()
        directory = hy.prototype_dir("demo")
        manifest = directory / "_index.yaml"
        data = hy.read_prototype("demo")
        for status in ("draft", "ready"):
            hy.write_yaml_file(manifest, {**data, "status": status})
            with self.assertRaises(hy.HyError):
                hy.read_prototype("demo")
        (directory / "index.html").write_text("<h1>Demo</h1>", encoding="utf-8")
        source = "261015-feat-sample"
        source_path = directory.parent / "iterations" / source
        source_path.mkdir()
        hy.write_yaml_file(source_path / "_index.yaml", {
            "id": source, "project": "demo", "stages": {"prd": "done", "dev": "pending", "smoke": "pending"},
        })
        for status in hy.PROTOTYPE_STATUSES:
            hy.write_yaml_file(manifest, {**data, "status": status, "source_iterations": [source]})
            self.assertEqual(hy.read_prototype("demo")["source_iterations"], [source])
        for bad in ([source, source], ["261015-feat-absent"], ["../other"], [False], "sample"):
            hy.write_yaml_file(manifest, {**data, "source_iterations": bad})
            with self.assertRaises(hy.HyError, msg=str(bad)):
                hy.read_prototype("demo")

    def test_prototype_source_requires_valid_workspace_scoped_iteration_metadata(self):
        self._project()
        source = "261015-feat-sample"
        source_path = hy.iteration_dir("demo", source)
        source_path.mkdir()
        manifest = hy.prototype_dir("demo") / "_index.yaml"
        data = {**hy.read_prototype("demo"), "source_iterations": [source]}
        hy.write_yaml_file(manifest, data)
        with self.assertRaises(hy.HyError):
            hy.read_prototype("demo")
        metadata = source_path / "_index.yaml"
        for invalid in ({}, [], {"id": source}, {"project": "demo"},
                        {"id": "261015-feat-other", "project": "demo"},
                        {"id": source, "project": "other"},
                        {"id": source, "project": "demo", "stages": []}):
            hy.write_yaml_file(metadata, invalid)
            rc, output = self._run(hy.main, ["prototype", "show", "demo"])
            self.assertEqual(rc, 2, output)
            self.assertIn("_index.yaml", output)
        hy.write_yaml_file(metadata, {"id": source, "project": "demo", "stages": {"prd": "done"}})
        self.assertEqual(hy.read_prototype("demo")["source_iterations"], [source])
        metadata.rename(source_path / "_index.before.yaml")
        metadata.symlink_to(source_path / "_index.before.yaml")
        with self.assertRaises(hy.HyError):
            hy.read_prototype("demo")

    def test_prototype_timestamp_overflow_fails_with_manifest_and_field_context(self):
        self._project()
        manifest = hy.prototype_dir("demo") / "_index.yaml"
        data = hy.read_prototype("demo")
        for field in ("created", "updated"):
            for invalid in ("not-a-time", "9999-12-31T23:59:59-23:59", "0001-01-01T00:00:00+23:59"):
                hy.write_yaml_file(manifest, {**data, field: invalid})
                rc, output = self._run(hy.main, ["prototype", "show", "demo"])
                self.assertEqual(rc, 2, output)
                self.assertIn(str(manifest), output)
                self.assertIn(field, output)
                self.assertNotIn("Traceback", output)
        rc, output = self._prototype_doctor(fix=True)
        self.assertEqual(rc, 1, output)
        self.assertIn("updated", output)

    def test_prototype_commands_reject_unregistered_projects_and_traversal(self):
        self._project()
        hy.write_yaml_file(hy.WORKSPACE_INDEX, {"schema": 1, "projects": {}})
        for action in ("init", "show", "preview"):
            for project in ("demo", "../demo", "unknown"):
                rc, output = self._run(hy.main, ["prototype", action, project])
                self.assertEqual(rc, 2, output)

    def test_prototype_doctor_allows_absent_legacy_directory_and_explicitly_migrates_it(self):
        self._project()
        directory = hy.prototype_dir("demo")
        directory.rename(directory.with_name("prototype-before"))
        iteration = directory.parent / "iterations/261015-feat-sample"
        iteration.mkdir()
        meta = iteration / "_index.yaml"
        meta.write_text("stages: {prd: done, dev: pending, smoke: pending}\n", encoding="utf-8")
        before = meta.read_bytes()
        rc, output = self._prototype_doctor()
        self.assertEqual(rc, 0, output)
        self.assertIn("prototype init demo", output)
        self.assertFalse(directory.exists())
        rc, output = self._prototype_doctor(fix=True)
        self.assertEqual(rc, 0, output)
        self.assertTrue((directory / "_index.yaml").is_file())
        self.assertEqual(meta.read_bytes(), before)
        rc, output = self._prototype_doctor()
        self.assertEqual(rc, 0, output)

    def test_prototype_doctor_flags_partial_scaffold_and_repairs_additively(self):
        self._project()
        directory = hy.prototype_dir("demo")
        manifest = directory / "_index.yaml"
        manifest.rename(directory / "_index.before.yaml")
        readme = directory / "README.md"
        readme.write_text("Preserve project-authored prototype notes", encoding="utf-8")
        before = readme.read_bytes()
        rc, output = self._prototype_doctor()
        self.assertEqual(rc, 1, output)
        self.assertIn("prototype init demo", output)
        self.assertFalse(manifest.exists())
        rc, output = self._prototype_doctor(fix=True)
        self.assertEqual(rc, 0, output)
        self.assertEqual(readme.read_bytes(), before)
        self.assertEqual(hy.read_prototype("demo")["status"], "planned")

    def test_prototype_doctor_does_not_repair_invalid_metadata(self):
        self._project()
        manifest = hy.prototype_dir("demo") / "_index.yaml"
        invalid = "schema: 3\nproject: other\n"
        manifest.write_text(invalid, encoding="utf-8")
        rc, output = self._prototype_doctor(fix=True)
        self.assertEqual(rc, 1, output)
        self.assertIn("_index.yaml", output)
        self.assertEqual(manifest.read_text(encoding="utf-8"), invalid)

    def test_prototype_init_failure_rolls_back_only_added_files(self):
        self._project()
        directory = hy.prototype_dir("demo")
        directory.rename(directory.with_name("prototype-before"))
        directory.mkdir()
        sentinel = directory / "index.html"
        sentinel.write_text("Existing design", encoding="utf-8")
        original_open = pathlib.Path.open
        def fail_readme(path, *args, **kwargs):
            if path == directory / "README.md" and args and args[0] == "x":
                raise OSError("injected scaffold failure")
            return original_open(path, *args, **kwargs)
        with mock.patch.object(pathlib.Path, "open", new=fail_readme):
            with self.assertRaises(hy.HyError):
                hy.ensure_prototype_scaffold("demo", "Demo")
        self.assertEqual(list(directory.iterdir()), [sentinel])
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "Existing design")

    def test_validate_iteration_id_rejects_traversal(self):
        for bad in ("../victim", "..\\victim", "/tmp/victim", "260901-feat-x/../../victim",
                    "260901-feat-x\n", "bad id", "", "260901-hack-x"):
            with self.assertRaises(hy.HyError, msg=bad):
                hy.validate_iteration_id(bad)
        self.assertEqual(hy.validate_iteration_id("260901-feat-a"), "260901-feat-a")

    def test_iter_show_and_close_refuse_ids_outside_iterations(self):
        self._project()
        victim_text = "schema: 1\nstatus: open\nstages: {smoke: pending}\n"
        victim = self.tmp / "victim" / "_index.yaml"
        victim.parent.mkdir()
        victim.write_text(victim_text, encoding="utf-8")
        traversal = argparse.Namespace(project="demo", iteration_id="../../../victim", force=True)
        with self.assertRaises(hy.HyError):
            self._run(hy.cmd_iter_close, traversal)
        self.assertEqual(victim.read_text(encoding="utf-8"), victim_text)
        with self.assertRaises(hy.HyError):
            self._run(hy.cmd_iter_show, argparse.Namespace(project="demo", iteration_id="../../../victim"))

    def test_session_set_rejects_invalid_iteration_id(self):
        with self.assertRaises(hy.HyError):
            self._run(hy.cmd_session_set, argparse.Namespace(project="demo", iteration_id="../../evil"))

    def test_iter_new_bad_id_fails_clean_without_artifacts(self):
        self._project()
        args = argparse.Namespace(project="demo", title="t", type="feat", slug=None, iteration_id="bad id")
        with mock.patch.dict(os.environ, {"HY_SESSION_ID": "audit-iter-new"}, clear=True):
            with self.assertRaises(hy.HyError):
                self._run(hy.cmd_iter_new, args)
        self.assertFalse((hy.WORKSPACE_ROOT / "demo" / "iterations" / "bad id").exists())

    def test_project_new_title_with_yaml_metacharacters_round_trips(self):
        title = "相册: 分享 #1 \"q\""
        description = "desc: with: colons\nsecond line"
        self._run(hy.cmd_project_new, argparse.Namespace(name="inj", title=title, description=description))
        profile = hy.read_yaml_file(hy.WORKSPACE_ROOT / "inj" / "profile.yaml")
        self.assertEqual(profile["title"], title)
        self.assertEqual(profile["description"], description)
        self.assertEqual(profile["project"], "inj")

    def test_iter_new_index_yaml_survives_special_title(self):
        self._project()
        title = "T: 冒号 #hash"
        with mock.patch.dict(os.environ, {"HY_SESSION_ID": "audit-iter-yaml"}, clear=True):
            rc, out = self._run(hy.cmd_iter_new, argparse.Namespace(
                project="demo", title=title, type="feat", slug=None, iteration_id=None))
            self.assertEqual(rc, 0, out)
        iter_dirs = list((hy.WORKSPACE_ROOT / "demo" / "iterations").iterdir())
        self.assertEqual(len(iter_dirs), 1)
        meta = hy.read_yaml_file(iter_dirs[0] / "_index.yaml")
        self.assertEqual(meta["title"], title)
        self.assertEqual(meta["status"], "open")
        self.assertEqual(meta["stages"]["prd"], "pending")

    def test_link_add_app_validation_precedes_symlink_creation(self):
        self._project()
        target = self.tmp / "realrepo"
        target.mkdir()
        args = argparse.Namespace(project="demo", repo="orphan", target=str(target), role="fullstack",
                                  lang=[], desc="", shared=False, app=["sub=api/sub"], note="",
                                  pending=False, force=False)
        with self.assertRaises(hy.HyError):
            self._run(hy.cmd_link_add, args)
        link = hy.WORKSPACE_ROOT / "demo" / "code_lib" / "orphan"
        self.assertFalse(link.is_symlink() or link.exists())
        profile = hy.read_yaml_file(hy.WORKSPACE_ROOT / "demo" / "profile.yaml")
        self.assertEqual(profile.get("repos"), {})
        args.role = "backend"
        rc, out = self._run(hy.cmd_link_add, args)
        self.assertEqual(rc, 0, out)
        self.assertTrue(link.is_symlink())

    def test_link_apply_counts_skipped_pending(self):
        self._project()
        ready = self.tmp / "readyrepo"
        ready.mkdir()
        self._run(hy.cmd_link_add, argparse.Namespace(
            project="demo", repo="ghost", target=str(self.tmp / "not-ready"), role="lib",
            lang=[], desc="", shared=False, app=[], note="", pending=True, force=False))
        self._run(hy.cmd_link_add, argparse.Namespace(
            project="demo", repo="ready", target=str(ready), role="lib",
            lang=[], desc="", shared=False, app=[], note="", pending=True, force=False))
        with mock.patch.object(hy, "resolve_language", return_value="zh"):
            rc, out = self._run(hy.cmd_link_apply, argparse.Namespace(project="demo"))
        self.assertEqual(rc, 0, out)
        self.assertIn("补链 1 个，仍 pending 1 个", out)
        profile = hy.read_yaml_file(hy.WORKSPACE_ROOT / "demo" / "profile.yaml")
        self.assertNotIn("pending", profile["repos"]["ready"])
        self.assertTrue(profile["repos"]["ghost"]["pending"])

    def test_link_status_and_list_flag_wrong_target(self):
        self._project()
        good = self.tmp / "goodrepo"
        good.mkdir()
        other = self.tmp / "otherrepo"
        other.mkdir()
        entry = {"role": "lib", "target": str(good)}
        self._run(hy.cmd_link_add, argparse.Namespace(
            project="demo", repo="moved", target=str(good), role="lib",
            lang=[], desc="", shared=False, app=[], note="", pending=False, force=False))
        link = hy.WORKSPACE_ROOT / "demo" / "code_lib" / "moved"
        self.assertEqual(hy.link_status("demo", "moved", entry), "ok")
        link.unlink()
        link.symlink_to(other)
        self.assertEqual(hy.link_status("demo", "moved", entry), "mismatch")
        with mock.patch.object(hy, "resolve_language", return_value="zh"):
            rc, out = self._run(hy.cmd_link_list, argparse.Namespace(project="demo"))
        self.assertIn("MISMATCH", out)
        self.assertIn("异常", out)
        link.unlink()
        link.symlink_to(self.tmp / "gone")
        self.assertEqual(hy.link_status("demo", "moved", entry), "broken")
        link.unlink()
        link.symlink_to(good)
        self.assertEqual(hy.link_status("demo", "moved", entry), "ok")

    def test_corrupted_prefs_yaml_fails_closed(self):
        hy.PREFS_FILE.parent.mkdir(parents=True, exist_ok=True)
        hy.PREFS_FILE.write_text("&a [*a]\n", encoding="utf-8")  # 自引用 → 非对象
        with self.assertRaises(hy.HyError):
            hy.load_lang_prefs()
        # 渲染用查询降级回系统 locale，且不得递归崩溃（报错文案本身需要语言）
        self.assertIn(hy.resolve_language(), hy.LANGUAGES)
        hy.PREFS_FILE.write_text("a: " + "[" * 20000 + "0" + "]" * 20000 + "\n", encoding="utf-8")
        with self.assertRaises(hy.HyError):
            hy.load_lang_prefs()
        self.assertIn(hy.resolve_language(), hy.LANGUAGES)

    def test_credential_patterns_detect_fine_grained_pat(self):
        # 样本一律拼接构造：发布层扫描 tests/ 源码时不得命中测试自身
        samples = (
            "github_pat_" + "11ABCDEFG0someLongTokenBody_1234567890abcdef",
            "ghp_" + "16C7e42F292c6912E7710c838347AE178B4a",
            "AKIA" + "IOSFODNN7EXAMPLE",
            "sk-" + "a1b2c3d4e5f6a7b8c9d0e1f2g3h4i5",
            "token" + " = 'supersecretvalue123'",
        )
        for sample in samples:
            self.assertTrue(any(p.search(sample) for p in hy.CREDENTIAL_PATTERNS), sample)
        self.assertFalse(any(p.search("no secrets here, just docs") for p in hy.CREDENTIAL_PATTERNS))

    def test_release_missing_files_flags_empty_root_and_passes_real(self):
        self.assertEqual(hy.release_missing_files(self.original["ROOT"]), [])
        problems = hy.release_missing_files(self.tmp / "empty")
        self.assertTrue(any("project/profile.yaml.tpl" in p for p in problems))
        self.assertTrue(any("iteration/_index.yaml.tpl" in p for p in problems))
        self.assertTrue(any("workflows" in p for p in problems))
        self.assertTrue(any("README.md" in p for p in problems))

    def test_release_check_passes_on_real_repo_with_new_checks(self):
        saved = {name: getattr(hy, name) for name in ("ROOT", "HY_DIR", "I18N_DIR")}
        for name in saved:
            setattr(hy, name, self.original[name])
        try:
            rc, out = self._run(hy.cmd_release_check, argparse.Namespace())
            self.assertEqual(rc, 0, out)
        finally:
            for name, value in saved.items():
                setattr(hy, name, value)

    def test_release_check_fails_on_pat_injection_and_missing_ci(self):
        ignore = shutil.ignore_patterns(".git", "workspace", "__pycache__", "session", "snapshots", ".agents")
        with tempfile.TemporaryDirectory() as raw:
            copy_root = pathlib.Path(raw) / "repo"
            shutil.copytree(self.original["ROOT"], copy_root, ignore=ignore)
            saved = {name: getattr(hy, name) for name in ("ROOT", "HY_DIR", "I18N_DIR")}
            hy.ROOT = copy_root
            hy.HY_DIR = copy_root / ".hy"
            hy.I18N_DIR = copy_root / ".hy" / "i18n"
            try:
                readme = copy_root / "README.md"
                readme.write_text(
                    readme.read_text(encoding="utf-8")
                    + "\n" + "github_pat_" + "11AAAAAAA0demoTOKENPLACEHOLDER9999\n",
                    encoding="utf-8",
                )
                rc, out = self._run(hy.cmd_release_check, argparse.Namespace())
                self.assertEqual(rc, 1, out)
                self.assertIn("README.md", out)
                shutil.rmtree(copy_root / ".github" / "workflows")
                rc, out = self._run(hy.cmd_release_check, argparse.Namespace())
                self.assertEqual(rc, 1, out)
                self.assertIn("workflows", out)
            finally:
                for name, value in saved.items():
                    setattr(hy, name, value)

    def _link_args(self, target, repo="repo", **changes):
        values = dict(project="demo", repo=repo, target=str(target), role="lib",
                      lang=[], desc="", shared=False, app=[], note="", pending=False, force=False)
        return argparse.Namespace(**{**values, **changes})

    def _release_copy(self):
        copy_root = self.tmp / "release"
        shutil.copytree(self.original["ROOT"], copy_root, ignore=shutil.ignore_patterns(
            ".git", "workspace", "__pycache__", "session", "snapshots", ".agents"))
        hy.ROOT = copy_root
        hy.HY_DIR = copy_root / ".hy"
        hy.I18N_DIR = hy.HY_DIR / "i18n"
        return copy_root

    def test_iteration_directory_and_metadata_symlinks_cannot_escape(self):
        self._project()
        victim = self.tmp / "victim.yaml"
        original = "status: open\nstages: {smoke: pending}\n"
        victim.write_text(original, encoding="utf-8")
        iteration = hy.WORKSPACE_ROOT / "demo/iterations/260908-fix-safe"
        iteration.mkdir()
        (iteration / "_index.yaml").symlink_to(victim)
        for fn in (hy.cmd_iter_show, hy.cmd_iter_close, hy.cmd_session_set):
            with self.assertRaises(hy.HyError):
                self._run(fn, argparse.Namespace(project="demo", iteration_id=iteration.name, force=True))
        self.assertEqual(victim.read_text(encoding="utf-8"), original)
        alias = iteration.parent / "260908-fix-alias"
        alias.symlink_to(iteration, target_is_directory=True)
        with self.assertRaises(hy.HyError):
            self._run(hy.cmd_iter_close, argparse.Namespace(project="demo", iteration_id=alias.name, force=True))

    def test_iter_list_rejects_project_traversal(self):
        self._project()
        with self.assertRaises(hy.HyError):
            self._run(hy.cmd_iter_list, argparse.Namespace(project="../outside"))

    def test_profile_repo_keys_checked_before_apply_or_remove(self):
        self._project()
        target = self.tmp / "target"
        target.mkdir()
        victim = self.tmp / "outside-link"
        victim.symlink_to(target, target_is_directory=True)
        profile = hy.read_profile("demo")
        profile["repos"]["../../../outside-link"] = {"target": str(target), "role": "lib", "pending": True}
        hy.write_yaml_file(hy.profile_path("demo"), profile)
        for fn, args in ((hy.cmd_link_apply, argparse.Namespace(project="demo")),
                         (hy.cmd_link_rm, argparse.Namespace(project="demo", repo="../../../outside-link"))):
            with self.assertRaises(hy.HyError):
                self._run(fn, args)
        self.assertTrue(victim.is_symlink())

    def test_project_and_code_lib_aliases_rejected(self):
        self._project()
        alias = hy.WORKSPACE_ROOT / "alias"
        alias.symlink_to(hy.WORKSPACE_ROOT / "demo", target_is_directory=True)
        with self.assertRaises(hy.HyError):
            hy.read_profile("alias")
        code = hy.WORKSPACE_ROOT / "demo/code_lib"
        code.rename(code.with_name("code_lib-backup"))
        target = self.tmp / "external"
        target.mkdir()
        code.symlink_to(target, target_is_directory=True)
        with self.assertRaises(hy.HyError):
            self._run(hy.cmd_link_add, self._link_args(target))
        self.assertEqual(list(target.iterdir()), [])

    def test_link_add_invalid_manifest_and_registry_leave_no_changes(self):
        self._project()
        target = self.tmp / "target"
        target.mkdir()
        manifest = target / "package.json"
        for content in ("[1]", '{"dependencies": []}'):
            manifest.write_text(content, encoding="utf-8")
            with self.assertRaises(hy.HyError):
                self._run(hy.cmd_link_add, self._link_args(target))
            self.assertFalse((hy.WORKSPACE_ROOT / "demo/code_lib/repo").exists())
            self.assertEqual(hy.read_profile("demo")["repos"], {})
        manifest.write_text("{}", encoding="utf-8")
        hy.write_yaml_file(hy.WORKSPACE_INDEX, {"projects": {}})
        with self.assertRaises(hy.HyError):
            self._run(hy.cmd_link_add, self._link_args(target))
        self.assertEqual(hy.read_profile("demo")["repos"], {})
        self.assertFalse((hy.WORKSPACE_ROOT / "demo/code_lib/repo").exists())

    def test_link_apply_preflights_conflicts_and_retries_existing_matching_link(self):
        self._project()
        for name in ("first", "second"):
            target = self.tmp / name
            target.mkdir()
            self._run(hy.cmd_link_add, self._link_args(target, repo=name, pending=True))
        code = hy.WORKSPACE_ROOT / "demo/code_lib"
        (code / "second").mkdir()
        with self.assertRaises(hy.HyError):
            self._run(hy.cmd_link_apply, argparse.Namespace(project="demo"))
        self.assertFalse((code / "first").is_symlink())
        (code / "second").rename(code / "second-backup")
        (code / "first").symlink_to(self.tmp / "first", target_is_directory=True)
        self._run(hy.cmd_link_apply, argparse.Namespace(project="demo"))
        self._run(hy.cmd_link_apply, argparse.Namespace(project="demo"))
        self.assertTrue((code / "second").is_symlink())
        self.assertFalse(any(e.get("pending") for e in hy.read_profile("demo")["repos"].values()))

    def test_link_force_write_failure_restores_link_and_registries(self):
        self._project()
        first, second = self.tmp / "first", self.tmp / "second"
        first.mkdir()
        second.mkdir()
        self._run(hy.cmd_link_add, self._link_args(first))
        profile_path = hy.profile_path("demo")
        original_profile = profile_path.read_bytes()
        original_index = hy.WORKSPACE_INDEX.read_bytes()
        writer = hy.write_yaml_file
        def fail_registry(path, data):
            if path == hy.WORKSPACE_INDEX:
                raise OSError("injected write failure")
            return writer(path, data)
        with mock.patch.object(hy, "write_yaml_file", side_effect=fail_registry):
            with self.assertRaises(hy.HyError):
                self._run(hy.cmd_link_add, self._link_args(second, force=True))
        self.assertEqual((hy.WORKSPACE_ROOT / "demo/code_lib/repo").resolve(), first.resolve())
        self.assertEqual(profile_path.read_bytes(), original_profile)
        self.assertEqual(hy.WORKSPACE_INDEX.read_bytes(), original_index)

    def test_prefs_decode_errors_and_falsy_objects_fail_cleanly(self):
        hy.PREFS_FILE.parent.mkdir(parents=True)
        for value in (b"[]", b"false", b"0", b"&a {language: *a}", b"\xff\xfe"):
            hy.PREFS_FILE.write_bytes(value)
            with self.assertRaises(hy.HyError):
                hy.load_lang_prefs()
            self.assertIn(hy.resolve_language(), hy.LANGUAGES)
        rc, _ = self._run(lambda _: hy.main(["lang"]), argparse.Namespace())
        self.assertEqual(rc, 2)

    def test_yaml_string_fields_round_trip_in_both_languages(self):
        for lang in hy.LANGUAGES:
            with mock.patch.object(hy, "resolve_language", return_value=lang):
                for project in (("on", "null", "false") if lang == "zh" else ("yes", "off", "true")):
                    title = 'A: # "quote"\n😀\x85\x81'
                    self._run(hy.cmd_project_new, argparse.Namespace(name=project, title=title, description=title))
                    with mock.patch.dict(os.environ, {"HY_SESSION_ID": "yaml-review"}, clear=True):
                        self._run(hy.cmd_iter_new, argparse.Namespace(project=project, title=title,
                            type="feat", slug=None, iteration_id="260908-feat-sample"))
                    profile = hy.read_profile(project)
                    meta = hy.read_yaml_file(hy.WORKSPACE_ROOT / project / "iterations/260908-feat-sample/_index.yaml")
                    self.assertEqual((profile["project"], meta["project"]), (project, project))
                    self.assertEqual((profile["title"], meta["title"]), (title, title))

    def test_release_git_quoted_filename_is_scanned(self):
        root = self._release_copy()
        subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
        fixture = root / "tests" / "中文样本.yaml"
        fixture.write_text("github_pat_" + "FAKE_AUDIT_VALUE_" * 3, encoding="utf-8")
        self.assertIn(fixture, hy.publish_layer_files())
        rc, out = self._run(hy.cmd_release_check, argparse.Namespace())
        self.assertEqual(rc, 1, out)
        self.assertIn(fixture.name, out)

    def test_release_detects_unquoted_and_json_credentials(self):
        root = self._release_copy()
        fixture = root / "tests" / "credential-fixture.yaml"
        for value in ("password" + ": audit-fixture-value", '"token"' + ': "audit-fixture-value"',
                      "APP_API_KEY" + "=audit-fixture-value"):
            fixture.write_text(value, encoding="utf-8")
            rc, out = self._run(hy.cmd_release_check, argparse.Namespace())
            self.assertEqual(rc, 1, out)

    def test_release_rejects_empty_ci_and_missing_bilingual_templates(self):
        root = self._release_copy()
        ci = root / ".github/workflows/ci.yml"
        backup = ci.read_bytes()
        ci.write_text("# empty\n", encoding="utf-8")
        rc, out = self._run(hy.cmd_release_check, argparse.Namespace())
        self.assertEqual(rc, 1, out)
        ci.write_bytes(backup)
        for lang in hy.LANGUAGES:
            template = hy.I18N_DIR / lang / "templates/project/profile.yaml.tpl"
            template.rename(self.tmp / (lang + "-profile-snapshot"))
        rc, out = self._run(hy.cmd_release_check, argparse.Namespace())
        self.assertEqual(rc, 1, out)

    def test_release_rejects_required_file_ignored_by_git(self):
        root = self._release_copy()
        subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
        ignore = root / ".gitignore"
        ignore.write_text(ignore.read_text(encoding="utf-8") + "\n/.github/workflows/\n", encoding="utf-8")
        rc, out = self._run(hy.cmd_release_check, argparse.Namespace())
        self.assertEqual(rc, 1, out)

    def test_language_install_refuses_linked_entry_file_before_rewriting(self):
        root = self._release_copy()
        destination = root / ".agents/skills/hy-old"
        destination.mkdir(parents=True)
        sentinel = destination / "keep.md"
        sentinel.write_text("keep", encoding="utf-8")
        victim = self.tmp / "external.md"
        victim.write_text("untouched", encoding="utf-8")
        if (root / "AGENTS.md").exists():
            (root / "AGENTS.md").rename(self.tmp / "entry-backup")
        (root / "AGENTS.md").symlink_to(victim)
        with self.assertRaises(hy.HyError):
            hy.install_language("en")
        self.assertEqual(victim.read_text(encoding="utf-8"), "untouched")
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")

    def test_doctor_reports_invalid_profile_without_traceback(self):
        self._project()
        hy.write_yaml_file(hy.profile_path("demo"), ["invalid"])
        with mock.patch.object(hy, "template_root", return_value=hy.HY_DIR / "templates"), \
                mock.patch.object(hy, "SHARED_DIR", hy.ROOT / "shared"):
            rc, output = self._run(hy.cmd_doctor, argparse.Namespace(fix=False))
        self.assertEqual(rc, 1, output)
        self.assertIn("profile.yaml", output)

    def test_status_reports_invalid_profile_without_traceback(self):
        self._project()
        hy.write_yaml_file(hy.profile_path("demo"), ["invalid"])
        rc, output = self._run(hy.main, ["status"])
        self.assertEqual(rc, 2, output)
        self.assertIn("profile.yaml", output)

    def test_language_install_restores_files_and_skills_on_copy_failure(self):
        root = self._release_copy()
        sentinel = root / ".agents/skills/hy-old/keep.md"
        sentinel.parent.mkdir(parents=True)
        sentinel.write_text("keep", encoding="utf-8")
        entry = root / "AGENTS.md"
        entry.write_text("previous entry", encoding="utf-8")
        original_copy = shutil.copyfile

        def fail_entry_copy(source, destination, *args, **kwargs):
            if pathlib.Path(source) == hy.I18N_DIR / "en/AGENTS.md":
                raise OSError("injected language copy failure")
            return original_copy(source, destination, *args, **kwargs)

        with mock.patch.object(shutil, "copyfile", side_effect=fail_entry_copy):
            with self.assertRaises(hy.HyError):
                hy.install_language("en")
        self.assertEqual(entry.read_text(encoding="utf-8"), "previous entry")
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")
        self.assertEqual([p.name for p in sentinel.parent.parent.iterdir()], ["hy-old"])

    def test_knowledge_freshness_compares_instants_not_timezone_text(self):
        self._project()
        target = self.tmp / "repo"
        target.mkdir()
        self._run(hy.cmd_link_add, self._link_args(target))
        self._run(hy.cmd_knowledge_init, argparse.Namespace(project="demo", force=False))
        index = hy.knowledge_index("demo")
        index["repos"]["repo"].update(files=["overview.md"], updated="2026-09-08T10:00:00+0800")
        hy.write_yaml_file(hy.knowledge_dir("demo") / "_index.yaml", index)
        with mock.patch.object(hy, "repo_last_commit", return_value="2026-09-08T03:00:00+00:00"):
            _, output = self._run(hy.cmd_knowledge_status, argparse.Namespace(project="demo"))
        self.assertIn("stale", output)

    def test_iteration_creation_rolls_back_when_binding_write_fails(self):
        self._project()
        with mock.patch.dict(os.environ, {"HY_SESSION_ID": "rollback-iteration"}, clear=True), \
                mock.patch.object(hy, "write_current_session", side_effect=OSError("injected failure")):
            with self.assertRaises(hy.HyError):
                self._run(hy.cmd_iter_new, argparse.Namespace(project="demo", title="Rollback",
                    type="feat", slug=None, iteration_id="260908-feat-rollback"))
            self.assertFalse(hy.current_session_path().exists())
        self.assertFalse((hy.WORKSPACE_ROOT / "demo/iterations/260908-feat-rollback").exists())

    def test_backend_app_paths_must_stay_relative_to_repository(self):
        for spec in ("app=../outside", "app=/outside", "app=C:\\outside", "app=..\\outside"):
            with self.assertRaises(hy.HyError):
                hy.parse_app_spec([spec])

    def test_knowledge_consumers_reject_malformed_nested_index(self):
        self._project()
        target = self.tmp / "repo"
        target.mkdir()
        self._run(hy.cmd_link_add, self._link_args(target))
        path = hy.knowledge_dir("demo") / "_index.yaml"
        for repos in (["invalid"], {"repo": []}, {"repo": {"files": "overview.md"}}):
            hy.write_yaml_file(path, {"project": "demo", "repos": repos})
            for argv in (["knowledge", "status", "--project", "demo"],
                         ["knowledge", "register", "--project", "demo", "--repo", "repo",
                          "--source", "bootstrap", "--file", "overview.md"]):
                rc, output = self._run(hy.main, argv)
                self.assertEqual(rc, 2, output)

    def test_release_ci_comments_do_not_count_as_validation_steps(self):
        root = self._release_copy()
        ci = root / ".github/workflows/ci.yml"
        ci.write_text("on: push\njobs:\n  smoke:\n    runs-on: ubuntu-latest\n"
                      "    steps:\n      - run: echo 'no validation'\n"
                      "# python -m unittest discover\n# python happlylong.py release-check\n", encoding="utf-8")
        rc, output = self._run(hy.cmd_release_check, argparse.Namespace())
        self.assertEqual(rc, 1, output)

    def test_release_requires_runtime_dependency(self):
        root = self._release_copy()
        (root / "requirements.txt").write_text("# empty\n", encoding="utf-8")
        rc, output = self._run(hy.cmd_release_check, argparse.Namespace())
        self.assertEqual(rc, 1, output)

    def test_release_rejects_unscannable_encoding(self):
        root = self._release_copy()
        fixture = root / "tests/encoded-fixture.yaml"
        fixture.write_bytes(("github_pat_" + "AUDIT_FIXTURE_" * 3).encode("utf-16"))
        rc, output = self._run(hy.cmd_release_check, argparse.Namespace())
        self.assertEqual(rc, 1, output)


class TestLinkExplicitRegistration(unittest.TestCase):
    """软链登记显式化回归：--role 必填、service 角色、--lang 显式声明、--desc 功能定位。"""

    SANDBOX_GLOBALS = (
        "ROOT", "WORKSPACE_ROOT", "WORKSPACE_INDEX", "HY_DIR", "I18N_DIR",
        "SESSION_DIR", "SESSION_BINDINGS_DIR", "PREFS_FILE",
    )

    def setUp(self):
        self.original = {name: getattr(hy, name) for name in self.SANDBOX_GLOBALS}
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="hy-link-explicit-"))
        hy.ROOT = self.tmp
        hy.WORKSPACE_ROOT = self.tmp / "workspace"
        hy.WORKSPACE_INDEX = self.tmp / "workspace" / "_index.yaml"
        hy.HY_DIR = self.tmp / ".hy"
        hy.I18N_DIR = self.original["I18N_DIR"]  # 只读复用真实双语模板
        hy.SESSION_DIR = self.tmp / ".hy" / "session"
        hy.SESSION_BINDINGS_DIR = self.tmp / ".hy" / "session" / "bindings"
        hy.PREFS_FILE = self.tmp / ".hy" / "session" / "prefs.yaml"

    def tearDown(self):
        for name, value in self.original.items():
            setattr(hy, name, value)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, fn, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = fn(*args)
        return rc, out.getvalue()

    def _project(self, name="demo"):
        rc, out = self._run(hy.cmd_project_new, argparse.Namespace(name=name, title="Demo", description=""))
        self.assertEqual(rc, 0, out)

    def _link_args(self, target, repo="repo", **changes):
        values = dict(project="demo", repo=repo, target=str(target), role="lib",
                      lang=[], desc="", shared=False, app=[], note="", pending=False, force=False)
        return argparse.Namespace(**{**values, **changes})

    def test_link_add_requires_explicit_role(self):
        parser = hy.build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["link", "add", "demo", "repo", "/abs/repo"])  # 缺 --role 必须拒绝
        parsed = parser.parse_args(["link", "add", "demo", "repo", "/abs/repo", "--role", "service"])
        self.assertEqual(parsed.role, "service")
        self.assertEqual(parsed.lang, [])
        self.assertEqual(parsed.desc, "")

    def test_service_role_supports_shared_app_routing(self):
        self._project()
        target = self.tmp / "svc"
        target.mkdir()
        rc, out = self._run(hy.cmd_link_add, self._link_args(
            target, repo="svc", role="service", shared=True, app=["demo=api/demo,internal/demo"]))
        self.assertEqual(rc, 0, out)
        entry = hy.read_profile("demo")["repos"]["svc"]
        self.assertEqual(entry["role"], "service")
        self.assertEqual(entry["backend_apps"]["demo"]["paths"], ["api/demo", "internal/demo"])
        # frontend/fullstack 仓仍然禁止 --app
        with self.assertRaises(hy.HyError):
            self._run(hy.cmd_link_add, self._link_args(
                target, repo="fe", role="frontend", force=True, app=["demo=api/demo"]))

    def test_explicit_lang_overrides_detection_and_pending_declaration(self):
        self._project()
        go_repo = self.tmp / "go_repo"
        go_repo.mkdir()
        (go_repo / "go.mod").write_text("module demo\n", encoding="utf-8")
        self._run(hy.cmd_link_add, self._link_args(go_repo, repo="go_repo", role="backend", lang=["Python", " go "]))
        entry = hy.read_profile("demo")["repos"]["go_repo"]
        self.assertEqual(entry["langs"], ["python", "go"])  # 显式声明优先且小写去重，不走探测
        pending_repo = self.tmp / "not-ready"
        self._run(hy.cmd_link_add, self._link_args(pending_repo, repo="later", role="frontend",
                                                   lang=["vue"], pending=True))
        entry = hy.read_profile("demo")["repos"]["later"]
        self.assertEqual(entry["langs"], ["vue"])  # pending 仓也可预先声明代码类型

    def test_desc_registration_validation_and_list_display(self):
        self._project()
        target = self.tmp / "fe"
        target.mkdir()
        self._run(hy.cmd_link_add, self._link_args(target, role="frontend", desc="负责 H5 端页面与交互"))
        self._run(hy.cmd_link_add, self._link_args(target, repo="bare", role="frontend", force=True))
        with mock.patch.object(hy, "resolve_language", return_value="zh"):
            rc, out = self._run(hy.cmd_link_list, argparse.Namespace(project="demo"))
        self.assertIn("# 负责 H5 端页面与交互", out)
        entry = hy.read_profile("demo")["repos"]["repo"]
        self.assertEqual(entry["desc"], "负责 H5 端页面与交互")
        self.assertNotIn("desc", hy.read_profile("demo")["repos"]["bare"])
        # profile 手工写坏 desc 必须被校验拦截
        profile_path = hy.WORKSPACE_ROOT / "demo" / "profile.yaml"
        broken = hy.read_yaml_file(profile_path)
        broken["repos"]["bare"]["desc"] = "   "
        hy.write_yaml_file(profile_path, broken)
        with self.assertRaises(hy.HyError):
            hy.read_profile("demo")


if __name__ == "__main__":
    unittest.main()
