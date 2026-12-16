"""网站生成代码可运行判定脚本（课题 2.4 最小原型，仅 Python 标准库）。

判定对象：模型生成的静态站点文件（HTML/JS）或 Python 小服务源码。
判定内容（全部静态完成，不真启动长服务）：
1. 语法解析   —— HTML 用 html.parser 实解析；Python 用 ast.parse；
                JS 只做括号平衡静态检查（标准库无 JS 解析器，
                此项在结果中如实标注「非完整语法解析」）。
2. 依赖引用   —— HTML 本地 src/href 必须存在（http(s)/锚点/data: 跳过）；
                Python import 必须可解析：标准库模块或同目录 .py 模块，
                第三方未装包记为不可解析（冻结口径，见下）。
3. 启动冒烟   —— HTML：标签闭合且 html/head/body 齐备；
                Python：静态检查入口（__main__ 守卫或 main/app 定义），
                不真启动服务（原型口径，正式评测须另定启动协议）。
4. 关键断言   —— 按需求条目逐项检查（标签/元素 id/输入类型/文本/路由等）。

冻结口径（登记在案，改口径必须升 JUDGE_VERSION）：
- Python 导入只认「标准库 + 同目录模块」；第三方包一律判不可解析，
  理由是评测环境不保证已安装，静态判定阶段不猜测环境。
- HTML 远程引用（http/https）不判存在性，只记跳过（网络可达性不在静态判定内）。

CLI（仓库根目录）：
    python3 src/judge.py <文件>                     # 只跑通用检查
    python3 src/judge.py <文件> --requirement REQ-001  # 带需求断言
输出 JSON 到 stdout。
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from html.parser import HTMLParser
from pathlib import Path

JUDGE_VERSION = "1.0.0"

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}

SKIP_REF_PREFIXES = ("http://", "https://", "#", "mailto:", "data:", "javascript:")


class HtmlProbe(HTMLParser):
    """一次遍历收集：标签闭合问题、标签集、id/class 集、input 类型、文本、引用、script 内容。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.closure_errors: list[str] = []
        self.tags: set[str] = set()
        self.ids: set[str] = set()
        self.classes: set[str] = set()
        self.input_types: set[str] = set()
        self.text_parts: list[str] = []
        self.refs: list[str] = []
        self.scripts: list[str] = []
        self._in_script = False
        self._script_buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        self._record(tag, attrs)
        if tag == "script":
            self._in_script = True
            self._script_buf = []
        if tag not in VOID_TAGS:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self._record(tag, attrs)

    def _record(self, tag, attrs):
        self.tags.add(tag)
        attr = dict(attrs)
        if attr.get("id"):
            self.ids.add(attr["id"])
        if attr.get("class"):
            self.classes.update(attr["class"].split())
        if tag == "input" and attr.get("type"):
            self.input_types.add(attr["type"].lower())
        for key in ("href", "src"):
            if attr.get(key):
                self.refs.append(attr[key])

    def handle_endtag(self, tag):
        if tag == "script" and self._in_script:
            self.scripts.append("".join(self._script_buf))
            self._in_script = False
        if tag in VOID_TAGS:
            return
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()
        elif tag in self.stack:
            self.closure_errors.append(f"</{tag}> 关闭时栈顶为 <{self.stack[-1]}>，嵌套错位")
            while self.stack and self.stack[-1] != tag:
                self.stack.pop()
            self.stack.pop()
        else:
            self.closure_errors.append(f"</{tag}> 无对应开标签")

    def handle_data(self, data):
        if self._in_script:
            self._script_buf.append(data)
        if data.strip():
            self.text_parts.append(data.strip())

    def finish(self):
        if self.stack:
            self.closure_errors.append(f"文件结束时仍未闭合: {self.stack}")
        return self


def _check(name: str, ok: bool, detail: str) -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail}


def _js_bracket_balance(source: str) -> tuple[bool, str]:
    """JS 括号平衡静态检查（跳过字符串内与注释内括号）。非完整语法解析。"""
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: list[str] = []
    i, n = 0, len(source)
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            end = source.find("\n", i)
            i = n if end == -1 else end + 1
            continue
        if ch == "/" and nxt == "*":
            end = source.find("*/", i + 2)
            if end == -1:
                return False, "JS 块注释未闭合"
            i = end + 2
            continue
        if ch in "'\"`":
            end = i + 1
            while end < n:
                if source[end] == "\\":
                    end += 2
                    continue
                if source[end] == ch:
                    break
                end += 1
            if end >= n:
                return False, f"JS 字符串在位置 {i} 未闭合"
            i = end + 1
            continue
        if ch in "([{":
            stack.append(ch)
        elif ch in ")]}":
            if not stack or stack[-1] != pairs[ch]:
                return False, f"JS 括号不匹配（位置 {i} 附近）"
            stack.pop()
        i += 1
    if stack:
        return False, f"JS 括号未闭合，剩余 {stack}"
    return True, "JS 括号平衡静态检查通过（非完整语法解析）"


def _local_refs(probe: HtmlProbe) -> list[str]:
    return [r for r in probe.refs if not r.startswith(SKIP_REF_PREFIXES)]


def _judge_html(path: Path, source: str, requirement: dict | None) -> list[dict]:
    checks: list[dict] = []
    probe = HtmlProbe()
    try:
        probe.feed(source)
        probe.close()
    except Exception as exc:  # html.parser 极少抛错，兜底记为解析失败
        return [_check("html_parse", False, f"HTML 解析异常: {exc}")]
    probe.finish()
    checks.append(_check("html_parse", True, "html.parser 解析完成"))
    checks.append(
        _check(
            "tag_closure",
            not probe.closure_errors,
            "标签全部闭合" if not probe.closure_errors else "; ".join(probe.closure_errors),
        )
    )
    missing_struct = [t for t in ("html", "head", "body") if t not in probe.tags]
    checks.append(
        _check(
            "smoke_structure",
            not missing_struct,
            "html/head/body 齐备（静态冒烟）"
            if not missing_struct
            else f"缺少结构标签: {missing_struct}",
        )
    )
    missing_refs = []
    for ref in _local_refs(probe):
        target = ref.split("#")[0].split("?")[0]
        if target and not (path.parent / target).exists():
            missing_refs.append(ref)
    checks.append(
        _check(
            "local_refs_exist",
            not missing_refs,
            "本地引用全部存在" if not missing_refs else f"本地引用缺失: {missing_refs}",
        )
    )
    if probe.scripts:
        results = [_js_bracket_balance(s) for s in probe.scripts]
        bad = [d for ok, d in results if not ok]
        checks.append(
            _check(
                "js_bracket_balance",
                not bad,
                "全部内联 JS 括号平衡（静态检查）" if not bad else "; ".join(bad),
            )
        )
    checks.extend(_run_assertions_html(probe, path, requirement))
    return checks


def _run_assertions_html(probe: HtmlProbe, path: Path, requirement: dict | None) -> list[dict]:
    if not requirement:
        return []
    out = []
    full_text = "\n".join(probe.text_parts)
    for idx, a in enumerate(requirement.get("assertions", [])):
        kind = a.get("kind")
        name = f"assertion[{idx}]:{kind}"
        if kind == "contains_tag":
            ok = a["tag"] in probe.tags
            detail = f"含 <{a['tag']}>" if ok else f"缺少 <{a['tag']}>"
        elif kind == "has_element_id":
            ok = a["id"] in probe.ids
            detail = f"id={a['id']} 存在" if ok else f"缺少 id={a['id']} 的元素"
        elif kind == "has_element_class":
            ok = a["class_name"] in probe.classes
            detail = f"class={a['class_name']} 存在" if ok else f"缺少 class={a['class_name']}"
        elif kind == "has_input":
            ok = a["input_type"].lower() in probe.input_types
            detail = f"含 type={a['input_type']} 的 input" if ok else f"缺少 type={a['input_type']} 的 input"
        elif kind == "contains_text":
            ok = a["text"] in full_text
            # 文本也可能出现在属性/脚本外其它位置时退回全文查找
            if not ok:
                ok = a["text"] in path.read_text(encoding="utf-8", errors="ignore")
            detail = f"页面含文本「{a['text']}」" if ok else f"页面不含文本「{a['text']}」"
        elif kind == "link_target_exists":
            ok = any(
                a["contains"] in r and (path.parent / r.split("#")[0]).exists()
                for r in _local_refs(probe)
            )
            detail = (
                f"存在指向含「{a['contains']}」的本地链接且目标存在"
                if ok
                else f"无可达的含「{a['contains']}」本地链接"
            )
        else:
            ok, detail = False, f"未知断言类型 {kind}（判定口径外）"
        out.append(_check(name, ok, detail))
    return out


def _judge_python(path: Path, source: str, requirement: dict | None) -> list[dict]:
    checks: list[dict] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        checks.append(_check("python_parse", False, f"语法错误 第{exc.lineno}行: {exc.msg}"))
        return checks
    checks.append(_check("python_parse", True, "ast.parse 通过"))

    stdlib = sys.stdlib_module_names
    unresolved: list[str] = []
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                names = []  # 相对导入记入下方相对模块检查
                mod = node.module or ""
                if mod and not (path.parent / (mod.replace(".", "/") + ".py")).exists():
                    unresolved.append(f"(相对导入 .{mod})")
            elif node.module:
                names = [node.module]
        for name in names:
            top = name.split(".")[0]
            if top in stdlib:
                continue
            if (path.parent / (top + ".py")).exists() or (path.parent / top).is_dir():
                continue
            unresolved.append(name)
    checks.append(
        _check(
            "imports_resolvable",
            not unresolved,
            "全部 import 可解析（标准库/同目录模块）"
            if not unresolved
            else f"不可解析 import: {sorted(set(unresolved))}（冻结口径：第三方包判不可解析）",
        )
    )

    has_main_guard = any(
        isinstance(n, ast.If)
        and isinstance(n.test, ast.Compare)
        and isinstance(n.test.left, ast.Name)
        and n.test.left.id == "__name__"
        for n in ast.walk(tree)
    )
    has_entry_def = any(
        isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in ("main", "app", "run")
        for n in tree.body
    )
    checks.append(
        _check(
            "smoke_entry_static",
            has_main_guard or has_entry_def,
            "有 __main__ 守卫或 main/app 入口定义（静态冒烟，未真启动长服务）"
            if (has_main_guard or has_entry_def)
            else "无 __main__ 守卫且无 main/app 入口定义（静态冒烟失败）",
        )
    )
    if requirement:
        literals = [
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        ]
        for idx, a in enumerate(requirement.get("assertions", [])):
            kind = a.get("kind")
            name = f"assertion[{idx}]:{kind}"
            if kind == "route_defined":
                ok = any(a["path"] in lit for lit in literals)
                detail = f"源码字符串含路由 {a['path']}" if ok else f"未找到路由字符串 {a['path']}"
            elif kind == "contains_text":
                ok = a["text"] in source
                detail = f"源码含文本「{a['text']}」" if ok else f"源码不含文本「{a['text']}」"
            else:
                ok, detail = False, f"断言类型 {kind} 不适用于 python_service"
            checks.append(_check(name, ok, detail))
    return checks


def judge_file(path: str | Path, requirement: dict | None = None) -> dict:
    """对单个文件跑全套判定，返回结构化结果（确定性：不依赖时间/随机数）。"""
    p = Path(path)
    source = p.read_text(encoding="utf-8", errors="replace")
    suffix = p.suffix.lower()
    if suffix == ".py":
        artifact_type, checks = "python_service", _judge_python(p, source, requirement)
    elif suffix in (".html", ".htm"):
        artifact_type, checks = "html", _judge_html(p, source, requirement)
    else:
        artifact_type = "unknown"
        checks = [_check("artifact_type", False, f"不支持的文件类型: {suffix}")]
    verdict = "pass" if all(c["ok"] for c in checks) else "fail"
    return {
        "file": str(path),
        "artifact_type": artifact_type,
        "requirement_id": (requirement or {}).get("id"),
        "judge_version": JUDGE_VERSION,
        "verdict": verdict,
        "checks": checks,
        "checks_passed": sum(1 for c in checks if c["ok"]),
        "checks_total": len(checks),
    }


def load_requirements(path: str | Path) -> dict[str, dict]:
    reqs: dict[str, dict] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            row = json.loads(line)
            reqs[row["id"]] = row
    return reqs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="网站生成代码可运行判定（静态）")
    parser.add_argument("files", nargs="+", help="待判定的 HTML/Python 文件")
    parser.add_argument("--requirement", help="需求编号，如 REQ-001")
    parser.add_argument(
        "--requirements",
        default=str(Path(__file__).resolve().parent.parent / "data" / "requirements_fixture.jsonl"),
        help="需求集 JSONL 路径",
    )
    args = parser.parse_args(argv)
    req = None
    if args.requirement:
        req = load_requirements(args.requirements).get(args.requirement)
        if req is None:
            print(json.dumps({"error": f"需求 {args.requirement} 不存在"}, ensure_ascii=False))
            return 2
    results = [judge_file(f, req) for f in args.files]
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
