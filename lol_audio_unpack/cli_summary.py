"""按请求汇总本次任务的异常和文件。新语法的精简输出不展开每个目标。"""

from collections import Counter


def _problems(row):
    """只投影失败项。保留原业务明细，摘要不重复计算共用包和逐目标转述。"""
    specific = [*row.get("issues", ()), *row.get("export_errors", ())]
    raised = row.get("error_code")
    if raised and not any(
        item.get("error_code") == raised
        and item.get("error_params") == row.get("error_params")
        for item in (*specific, *row.get("targets", ()))
    ):
        yield {
            k: row[k]
            for k in ("error", "error_code", "error_params", "stage", "shared_with")
            if k in row
        }
    yield from specific


def failure_reason(result):
    """全败时把首个独立原因提升到顶层，完整的失败范围仍在对应行。"""
    if result.get("error_code"):
        return
    for row in (result, *result.get("targets", ())):
        for issue in _problems(row):
            if issue.get("error_code") and not issue.get("shared_with"):
                if row is not result and not row.get("error_code"):
                    failure_reason(row)
                for key in ("error_code", "error", "error_params", "stage", "choice"):
                    if key in issue:
                        result.setdefault(key, issue[key])
                return


def problem_summary(result):
    counts, examples = Counter(), []
    for row in (result, *result.get("targets", ())):
        for entry in _problems(row):
            if entry.get("shared_with"):
                continue
            code = entry.get("error_code", "operation_failed")
            counts[code] += 1
            if len(examples) < 3:
                examples.append({"target": row.get("target"), **entry})
        counts.update(row.get("issue_counts", {}))
        for entry in row.get("issue_examples", ()):
            if len(examples) >= 3:
                break
            examples.append({"target": row.get("target"), **entry})
    return {"total": counts.total(), "reasons": dict(counts), "examples": examples}


def _totals(result):
    if "totals" in result:
        return result["totals"]
    from .app.report import totals

    if result.get("stage") in {"preferences", "source"}:
        # 来源尚未确认，不能把尚未展开的整批目标算成一个已失败的英雄。
        return totals([], 0, 0)
    return totals([result], 1, 0)


def summarize(result):
    """按请求汇总，避免给自动化返回数百条重复的目标或文件记录。"""
    keep = (
        "status",
        "request",
        "source",
        "versions",
        "locale",
        "total_ms",
        "stage",
        "error_code",
        "error",
        "error_params",
        "choice",
        "hint",
        "limitations",
        "target_changes",
        "stopped",
        "version_dir",
        "baseline_complete",
        "export",
        "search",
    )
    report = {k: result[k] for k in keep if k in result}
    report.update(totals=_totals(result), exceptions=problem_summary(result))
    request = result["request"]
    report["request"] = {
        key: value
        for key, value in request.items()
        if value is not None
        and value is not False
        and value != []
        and value != ()
        and key
        not in {
            "layout_names",
            "input_ext",
            "organized",
            "descriptive",
            "name_language",
            "naming_language",
            "language",
            "preferred_events",
            "layout_skin_ids",
            "layout_multiple_ids",
        }
    }
    if output := (
        request.get("export")
        or request.get("collect")
        or request.get("output")
        or request.get("to")
    ):
        report["output"] = output
    return report
